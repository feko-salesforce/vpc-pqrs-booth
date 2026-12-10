#!/usr/bin/env python3
"""Agent workflow kit v2: Git-backed task coordination for local and team mode.

State lives on a `workflow-state` branch: in the repository itself (local mode) or on the shared remote
(team mode). Every change is one commit holding `state.json` plus one immutable event file, advanced with
a fast-forward push, so concurrent writers retry instead of overwriting each other. Python standard
library only; Git (and `gh` for GitHub pull requests) handle authentication.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

SCHEMA_VERSION = 2
STATE_BRANCH = 'workflow-state'
STATUSES = ('todo', 'in_progress', 'blocked', 'review', 'done', 'cancelled')
ACTIVE = ('in_progress', 'blocked', 'review')
CLOSED = ('done', 'cancelled')
LOG_EVENTS = ('START', 'PROGRESS', 'BLOCKED', 'DONE', 'NOTE', 'STOPPED')
MERGE_POLICIES = ('auto', 'checks', 'approval')
MERGE_METHODS = ('merge', 'squash', 'rebase')
RULE_TARGETS = ('branch', 'pr_title', 'commit', 'paths')
BOARD_TARGETS = ('branch', 'pr_title')  # checked on the board; commit and paths rules are checked at publish
TEMPLATE_VARS = {'branch_template': ('id', 'area', 'slug'), 'pr_title_template': ('id', 'area', 'title', 'slug')}
RULE_FIELDS = ('label', 'target', 'match', 'patterns', 'expect', 'severity', 'message', 'areas', 'source')
SPEC_FIELDS = ('title', 'description', 'acceptance', 'area', 'branch', 'depends_on', 'owns', 'docs')
# Salesforce POC layer (AyeEye ADR-0005): optional org settings, a deploy lock and deploy records.
SALESFORCE_FIELDS = ('orgs', 'default_org', 'area_orgs', 'prefix', 'deploy_lock', 'dev_deploy_hours')
ORG_FIELDS = ('alias', 'kind', 'shared')
ORG_KINDS = ('sandbox', 'scratch', 'developer', 'production')
DEPLOY_LOCK_POLICIES = ('off', 'warn', 'block')
DEPLOY_KINDS = ('deploy', 'retrieve')
DEPLOY_MODES = ('official', 'dev')
DEPLOY_RESULTS = ('ok', 'failed')
SCOPE_KINDS = ('source-dir', 'metadata', 'manifest')
DEFAULT_AREAS = [
    {'id': 'agentforce', 'label': 'Agentforce', 'color': '#8B5CF6'},
    {'id': 'web', 'label': 'Web experience', 'color': '#0EA5E9'},
    {'id': 'heroku', 'label': 'Heroku', 'color': '#DB2777'},
    {'id': 'experience-cloud', 'label': 'Experience Cloud', 'color': '#F59E0B'},
    {'id': 'platform', 'label': 'Salesforce platform', 'color': '#10B981'},
    {'id': 'other', 'label': 'Other', 'color': '#64748B'},
]
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')
COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
ALIAS_RE = re.compile(r'^[A-Za-z0-9<][A-Za-z0-9._@+<>-]{0,79}$')
PREFIX_RE = re.compile(r'^[A-Za-z<][A-Za-z0-9_<>]{0,19}$')
SCOPE_RE = re.compile(r'^(source-dir|metadata|manifest) [^\s|`][^|`]{0,299}$')
SHA_RE = re.compile(r'^[0-9a-f]{40}$')


class Failure(Exception):
    """A refused operation. `code` is shared with the dashboard (replayed via fixtures/transitions.json)."""

    def __init__(self, message, code='invalid'):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------------------------------
# Pure protocol: state transitions with no Git or network access. Mirrored by the dashboard and
# exercised by fixtures/transitions.json in both languages.
# ---------------------------------------------------------------------------------------------------

def identifier(value, what='ID'):
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise Failure(f'{what} must use letters, digits, dots, underscores or hyphens (max 100): {value!r}')
    return value


def check_branch(name, base):
    ok = (isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,199}', name)
          and '..' not in name and '//' not in name and '/.' not in name
          and not name.endswith(('/', '.', '.lock')))
    if not ok or name in (base, STATE_BRANCH, 'main', 'master', 'HEAD'):
        raise Failure(f'invalid task branch: {name!r}')
    return name


def check_path(value, what='owned path'):
    if (not isinstance(value, str) or not value.strip() or value.startswith('/') or '\\' in value
            or '..' in value.split('/') or len(value) > 300):
        raise Failure(f'invalid {what}: {value!r} (use a path relative to the repository root)')
    return value.strip()


def default_settings(base='main'):
    return {'base': base, 'merge_policy': 'checks', 'check_command': None, 'stale_minutes': 15,
            'areas': [dict(a) for a in DEFAULT_AREAS], 'branch_template': 'feat/{id}',
            'pr_title_template': '{title}', 'merge_method': 'merge', 'required_checks': [], 'rules': []}


def normalize_settings(state):
    """Fill in settings added after a board was created (v2 boards from before repo rules)."""
    if isinstance(state, dict) and isinstance(state.get('settings'), dict):
        for key, value in default_settings(state['settings'].get('base', 'main')).items():
            state['settings'].setdefault(key, value)
    return state


# --- Repo rules: templates and declarative patterns (no commands, so a dashboard edit cannot run code) ---

def slugify(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:40].strip('-') or 'task'


def render(template, task):
    title = task.get('title') or task['id']
    values = {'id': task['id'], 'area': task.get('area') or 'other', 'title': title, 'slug': slugify(title)}
    return re.sub(r'\{([A-Za-z_]+)\}', lambda m: values.get(m.group(1), m.group(0)), template)


def check_template(key, value, base):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise Failure(f'{key} must be 1-200 characters')
    value = value.strip()
    allowed = TEMPLATE_VARS[key]
    for name in re.findall(r'\{([^{}]*)\}', value):
        if name not in allowed:
            raise Failure(f'{key} can use ' + ', '.join('{' + v + '}' for v in allowed) + ', not {' + name + '}')
    if key == 'branch_template':
        if '{id}' not in value:
            raise Failure('branch_template must include {id} so every task gets its own branch')
        sample = render(value, {'id': 'example', 'area': 'web', 'title': 'Example task'})
        try:
            check_branch(sample, base)
        except Failure:
            raise Failure(f'branch_template does not produce a valid branch name (example: {sample})')
    return value


def branch_taken(state, branch, tid):
    return any(o != tid and t['branch'] == branch and t['status'] != 'cancelled' for o, t in state['tasks'].items())


def rebranch(state, old_template):
    """After a branch_template change, move tasks that still follow the old template and have not started."""
    moved = {}
    for tid in sorted(state['tasks']):
        task = state['tasks'][tid]
        if task['status'] in CLOSED or task['started_at'] or task['published_sha']:
            continue
        if task['branch'] != render(old_template, task):
            continue
        new = template_branch_or_none(state, task)
        if new and new != task['branch'] and not branch_taken(state, new, tid):
            moved[tid] = {'from': task['branch'], 'to': new}
            task['branch'] = new
    return moved


def template_branch_or_none(state, task):
    try:
        return template_branch(state, task)
    except Failure:
        return None


def template_branch(state, task):
    branch = render(state['settings']['branch_template'], task)
    try:
        return check_branch(branch, state['settings']['base'])
    except Failure:
        raise Failure(f'the branch template produced an invalid branch ({branch}); set a branch for this task')


def regex_escape(text):
    return re.sub(r'([.^$*+?()\[\]{}|\\/])', r'\\\1', text)


def check_regex(pattern):
    # Keep to the subset Python and JavaScript read the same way (the dashboard evaluates rules too).
    if re.search(r'\(\?P|\(\?<[A-Za-z]|\(\?[aiLmsux-]+[:)]|\(\?[>#]|\\[AZzpPk]|[*+?}]\+', pattern):
        raise Failure(f'regex {pattern} uses syntax that differs between Python and JavaScript '
                      '(named groups, inline flags, comments, \\A/\\Z/\\p, atomic or possessive matching)')
    try:
        re.compile(pattern)
    except re.error as exc:
        raise Failure(f'invalid regex {pattern}: {exc}')
    return pattern


def glob_regex(pattern):
    """GitHub-style branch/path filters: * stays within a segment, ** crosses segments, ? and [...]."""
    out, i = '', 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out, i = out + '(?:.*/)?', i + 3
        elif pattern.startswith('**', i):
            out, i = out + '.*', i + 2
        elif pattern[i] == '*':
            out, i = out + '[^/]*', i + 1
        elif pattern[i] == '?':
            out, i = out + '[^/]', i + 1
        elif pattern[i] == '[' and pattern.find(']', i + 2) != -1 and pattern[i + 1:pattern.find(']', i + 2)].lstrip('!'):
            end = pattern.find(']', i + 2)
            body = pattern[i + 1:end]
            negate = body.startswith('!')
            chars = ''.join(c if c == '-' or re.fullmatch(r'[A-Za-z0-9]', c) else '\\' + c for c in body[1 if negate else 0:])
            out, i = out + '[' + ('^' if negate else '') + chars + ']', end + 1
        else:
            out, i = out + regex_escape(pattern[i]), i + 1
    return out


def globs_match(patterns, value):
    """GitHub filter semantics: the last matching pattern wins, and a leading ! excludes."""
    result = False
    for pattern in patterns:
        negate = pattern.startswith('!')
        if re.fullmatch(glob_regex(pattern[1:] if negate else pattern), value):
            result = not negate
    return result


def rule_matches(rule, value):
    if rule['match'] == 'regex':
        return any(re.search(p, value) for p in rule['patterns'])
    return globs_match(rule['patterns'], value)


def rule_passes(rule, value):
    return rule_matches(rule, value) == (rule['expect'] == 'match')


def rule_applies(rule, task):
    return not rule['areas'] or (task or {}).get('area') in rule['areas']


TARGET_LABELS = {'branch': 'branch', 'pr_title': 'PR title', 'commit': 'commit', 'paths': 'path'}


def violation_text(rule, values):
    verb = 'does not match' if rule['expect'] == 'match' else 'matches forbidden'
    text = f'{rule["label"]}: {TARGET_LABELS[rule["target"]]} "{values[0]}" {verb} {", ".join(rule["patterns"])}'
    if len(values) > 1:
        text += f' (+{len(values) - 1} more)'
    return text + (f'. {rule["message"]}' if rule['message'] else '')


def describe_rule(rule):
    verb = 'must match' if rule['expect'] == 'match' else 'must not match'
    scope = f' (areas: {", ".join(rule["areas"])})' if rule['areas'] else ''
    text = f'[{rule["severity"]}] {TARGET_LABELS[rule["target"]]} {verb} {", ".join(rule["patterns"])} ({rule["match"]}){scope}'
    return f'{rule["label"]}: {text}' + (f'. {rule["message"]}' if rule['message'] else '')


def board_value(state, task, target):
    return task['branch'] if target == 'branch' else render(state['settings']['pr_title_template'], task)


def task_violations(state, task):
    """Branch and PR title rules this task breaks: [(rule, [value])]."""
    out = []
    for rule in state['settings']['rules']:
        if rule['target'] in BOARD_TARGETS and rule_applies(rule, task):
            value = board_value(state, task, rule['target'])
            if not rule_passes(rule, value):
                out.append((rule, [value]))
    return out


def work_violations(state, task, values):
    """Commit and path rules broken by the work on a task branch. values: {'commit': [subjects], 'paths': [...]}."""
    out = []
    for rule in state['settings']['rules']:
        if rule['target'] not in BOARD_TARGETS and rule_applies(rule, task):
            bad = [v for v in values.get(rule['target']) or [] if not rule_passes(rule, v)]
            if bad:
                out.append((rule, bad))
    return out


def enforce_rules(state, task):
    for rule, values in task_violations(state, task):
        if rule['severity'] == 'block':
            raise Failure(violation_text(rule, values), 'rule')


def clean_rule(state, record):
    rid = record['id']
    label = record.get('label')
    if label is not None and not isinstance(label, str):
        raise Failure('rule label must be text')
    label = (label or '').strip() or rid
    if len(label) > 100:
        raise Failure('rule label must be at most 100 characters')
    if record.get('target') not in RULE_TARGETS:
        raise Failure('rule target must be one of ' + ', '.join(RULE_TARGETS))
    if record.get('match') not in ('glob', 'regex'):
        raise Failure('rule match must be glob or regex')
    patterns = record.get('patterns')
    patterns = [patterns] if isinstance(patterns, str) else patterns
    patterns = str_list(patterns, 'rule patterns', 20)
    if not patterns:
        raise Failure('a rule needs at least one pattern')
    for pattern in patterns:
        if len(pattern) > 300 or (record['match'] == 'glob' and not pattern.lstrip('!')):
            raise Failure(f'invalid pattern: {pattern}')
        if record['match'] == 'regex':
            check_regex(pattern)
    if record['match'] == 'glob' and all(p.startswith('!') for p in patterns):
        raise Failure('a glob rule needs at least one pattern without ! (for example: **, !docs/**)')
    if record.get('expect') not in ('match', 'no_match'):
        raise Failure('rule expect must be match or no_match')
    if record.get('severity') not in ('warn', 'block'):
        raise Failure('rule severity must be warn or block')
    message = record.get('message')
    if message is not None and (not isinstance(message, str) or len(message) > 300):
        raise Failure('rule message must be text (max 300 characters)')
    known = [a['id'] for a in state['settings']['areas']]
    areas = str_list(record.get('areas') or [], 'rule areas', 50)
    for area in areas:
        if area not in known:
            raise Failure(f'unknown area: {area}')
    if record.get('source') not in ('manual', 'detected'):
        raise Failure('rule source must be manual or detected')
    return {'id': rid, 'label': label, 'target': record['target'], 'match': record['match'], 'patterns': patterns,
            'expect': record['expect'], 'severity': record['severity'], 'message': (message or '').strip() or None,
            'areas': areas, 'source': record['source']}


def new_rule(rid):
    return {'id': rid, 'label': None, 'target': 'branch', 'match': 'glob', 'patterns': [], 'expect': 'match',
            'severity': 'warn', 'message': None, 'areas': [], 'source': 'manual'}


def refresh_rule_flags(state, now):
    """One flag per broken rule on each open task. Branch/PR title flags follow the board; commit and path
    flags are set at publish and only dropped here when their rule is removed or the task closes."""
    rules = {r['id']: r for r in state['settings']['rules']}
    for task in state['tasks'].values():
        open_task = task['status'] not in CLOSED
        desired = {}
        if open_task:
            for rule, values in task_violations(state, task):
                desired[rule['id']] = violation_text(rule, values)
        kept = []
        for flag in task['flags']:
            if flag['type'] != 'rule':
                kept.append(flag)
                continue
            rule = rules.get(flag.get('rule'))
            if rule is None or not open_task:
                continue
            if rule['target'] not in BOARD_TARGETS:
                kept.append(flag)
            elif rule['id'] in desired:
                message = desired.pop(rule['id'])
                if message != flag['message']:
                    flag.update(message=message, resolved=False, resolved_by=None, resolved_at=None)
                kept.append(flag)
        for rid, message in desired.items():
            kept.append({'id': 'rule-' + rid, 'type': 'rule', 'rule': rid, 'paths': [], 'message': message,
                         'resolved': False, 'resolved_by': None, 'resolved_at': None, 'at': now})
        task['flags'] = kept


def new_state(base='main'):
    return {'version': SCHEMA_VERSION, 'settings': default_settings(base), 'tasks': {}}


def blank_task(task_id, now):
    return {'id': task_id, 'title': task_id, 'description': '', 'acceptance': [], 'area': None,
            'branch': 'feat/' + task_id, 'depends_on': [], 'owns': [], 'docs': [],
            'status': 'todo', 'assignee': None, 'owner': None, 'revision': 1, 'acked_revision': 0,
            'changed_fields': [], 'published_sha': None, 'pr': None, 'approved_sha': None,
            'merged_sha': None, 'flags': [], 'split_from': None, 'split_into': [],
            'created_at': now, 'updated_at': now, 'started_at': None, 'last_event': None}


def segments(pattern):
    # Directory segments before the first wildcard segment: "src/a/**" -> [src, a].
    out = []
    for part in pattern.strip('/').split('/'):
        if re.search(r'[*?\[]', part):
            break
        out.append(part)
    return out


def overlap_pairs(left, right):
    """Conservative ownership comparison. A hit is a flag for people to check, never a refusal."""
    hits = []
    for a in left:
        for b in right:
            sa, sb = segments(a), segments(b)
            n = min(len(sa), len(sb))
            if sa[:n] == sb[:n]:
                hits.append(a if a == b else f'{a} <> {b}')
    return hits


def dep_satisfied(state, dep):
    # A cancelled dependency no longer blocks; splitting rewires dependents to the new parts first.
    return state['tasks'][dep]['status'] in CLOSED


def unmet(state, task):
    return [d for d in task['depends_on'] if d in state['tasks'] and not dep_satisfied(state, d)]


def refresh_overlaps(state, now):
    tasks = state['tasks']
    for tid, task in tasks.items():
        desired = {}
        if task['status'] in ACTIVE:
            for oid, other in tasks.items():
                if oid != tid and other['status'] in ACTIVE:
                    hits = overlap_pairs(task['owns'], other['owns'])
                    if hits:
                        desired[oid] = hits
        kept = []
        for flag in task['flags']:
            if flag['type'] != 'overlap':
                kept.append(flag)
            elif flag.get('with') in desired:
                paths = desired.pop(flag['with'])
                if paths != flag.get('paths'):
                    flag.update(paths=paths, resolved=False, resolved_by=None, resolved_at=None)
                kept.append(flag)
        for oid in sorted(desired):
            kept.append({'id': 'overlap-' + oid, 'type': 'overlap', 'with': oid, 'paths': desired[oid],
                         'message': f'owned paths overlap with active task {oid}', 'resolved': False,
                         'resolved_by': None, 'resolved_at': None, 'at': now})
        task['flags'] = kept


def str_list(value, what, limit=200, check=None):
    if not isinstance(value, list) or len(value) > limit:
        raise Failure(f'{what} must be a list (max {limit})')
    out = []
    for item in value:
        if not isinstance(item, str):
            raise Failure(f'{what} entries must be text')
        item = item.strip()
        if item and item not in out:
            out.append(check(item) if check else item)
    return out


def clean_fields(state, tid, fields):
    if not isinstance(fields, dict):
        raise Failure('fields must be an object')
    unknown = set(fields) - set(SPEC_FIELDS)
    if unknown:
        raise Failure('unknown task fields: ' + ', '.join(sorted(unknown)))
    out = {}
    for key, value in fields.items():
        if key == 'title':
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise Failure('title must be 1-200 characters')
            out[key] = value.strip()
        elif key == 'description':
            if not isinstance(value, str) or len(value) > 20000:
                raise Failure('description must be text (max 20000 characters)')
            out[key] = value
        elif key == 'acceptance':
            out[key] = str_list(value, 'acceptance', 100)
        elif key == 'area':
            if value is not None and value not in [a['id'] for a in state['settings']['areas']]:
                raise Failure(f'unknown area: {value!r}')
            out[key] = value
        elif key == 'branch':
            out[key] = check_branch(value, state['settings']['base'])
        elif key == 'depends_on':
            deps = str_list(value, 'depends_on', 100, lambda d: identifier(d, 'dependency'))
            for dep in deps:
                if dep == tid:
                    raise Failure('a task cannot depend on itself')
                if dep not in state['tasks']:
                    raise Failure(f'unknown dependency: {dep}', 'not_found')
            out[key] = deps
        elif key == 'owns':
            out[key] = str_list(value, 'owns', 200, check_path)
        elif key == 'docs':
            out[key] = str_list(value, 'docs', 100, lambda d: check_path(d, 'doc path'))
    return out


def check_graph(state):
    tasks = state['tasks']
    branches = {}
    for tid, task in tasks.items():
        if task['status'] != 'cancelled':
            if task['branch'] in branches:
                raise Failure(f'branch {task["branch"]} is used by {branches[task["branch"]]} and {tid}', 'conflict')
            branches[task['branch']] = tid
    visiting, visited = set(), set()

    def visit(tid, path):
        if tid in visiting:
            raise Failure('dependency cycle: ' + ' -> '.join(path + [tid]))
        if tid in visited:
            return
        visiting.add(tid)
        for dep in tasks[tid]['depends_on']:
            if dep in tasks:
                visit(dep, path + [tid])
        visiting.discard(tid)
        visited.add(tid)

    for tid in tasks:
        visit(tid, [])


def get_task(state, op):
    tid = identifier(op.get('task'), 'task')
    task = state['tasks'].get(tid)
    if task is None:
        raise Failure('unknown task: ' + tid, 'not_found')
    return tid, task


def require_owner(task, actor, op):
    session = identifier(op.get('session'), 'session')
    if task['owner'] != {'human': actor, 'session': session}:
        raise Failure('task belongs to another human/session or has no owner', 'forbidden')
    return session


def op_create(state, op, actor, now):
    tid = identifier(op.get('task'), 'task')
    if tid in state['tasks']:
        raise Failure('task already exists: ' + tid, 'conflict')
    task = blank_task(tid, now)
    fields = clean_fields(state, tid, op.get('fields') or {})
    task.update(fields)
    if 'branch' not in fields:
        task['branch'] = template_branch(state, task)
    if op.get('assignee') is not None:
        task['assignee'] = identifier(op['assignee'], 'assignee')
    enforce_rules(state, task)
    state['tasks'][tid] = task
    check_graph(state)
    return {'type': 'CREATED', 'task': tid, 'details': {'spec': {k: task[k] for k in SPEC_FIELDS}}}


def op_edit(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED:
        raise Failure(f'task is {task["status"]}; reopen it before editing', 'state')
    expected = op.get('expected_revision')
    if expected is not None and expected != task['revision']:
        raise Failure(f'task changed since you loaded it (now revision {task["revision"]}); reload and retry', 'conflict')
    fields = clean_fields(state, tid, op.get('fields') or {})
    started = bool(task['started_at'] or task['published_sha'])
    if 'branch' in fields and fields['branch'] != task['branch'] and started:
        raise Failure('the branch cannot change after work has started', 'state')
    if 'branch' not in fields and not started and task['branch'] == template_branch_or_none(state, task):
        # The branch still follows the template, so it follows title/area edits until work starts.
        follow = template_branch_or_none(state, {**task, **fields})
        if follow and follow != task['branch'] and not branch_taken(state, follow, tid):
            fields['branch'] = follow
    changes = {k: {'from': task[k], 'to': v} for k, v in fields.items() if task[k] != v}
    if not changes:
        return None
    before = {r['id'] for r, _ in task_violations(state, task)}
    for rule, values in task_violations(state, {**task, **fields}):
        # Only a change that newly breaks a blocking rule is refused; existing tasks are flagged instead.
        if rule['severity'] == 'block' and rule['id'] not in before:
            raise Failure(violation_text(rule, values), 'rule')
    task.update(fields)
    task['revision'] += 1
    session = op.get('session')
    own_edit = bool(task['owner'] and session and task['owner'].get('session') == session)
    if own_edit:
        # The owning session made this edit itself: it already knows, so do not report SPEC CHANGED to it.
        task['acked_revision'] = task['revision']
    elif task['owner']:
        task['changed_fields'] = sorted(set(task['changed_fields']) | set(changes))
    draft = bool(op.get('draft'))
    if draft:
        task['spec_draft'] = True
    else:
        task.pop('spec_draft', None)  # a human edit counts as a review of the spec
    check_graph(state)
    details = {'revision': task['revision'], 'changes': changes}
    if draft:
        details['draft'] = True
    return {'type': 'EDITED', 'task': tid, 'details': details}


def op_spec_file(state, op, actor, now):
    # Records which version of coordination/tasks/<id>.md the board has accounted for (adopted or kept).
    tid, task = get_task(state, op)
    sha = str(op.get('sha') or '')
    if not sha or task.get('file_sha') == sha:
        return None
    task['file_sha'] = sha
    return {'type': 'SPEC_FILE_SYNCED', 'task': tid, 'session': op.get('session'), 'details': {'sha': sha, 'adopted': bool(op.get('adopted'))}}


def op_confirm_spec(state, op, actor, now):
    tid, task = get_task(state, op)
    if not task.get('spec_draft'):
        return None
    task.pop('spec_draft')
    return {'type': 'SPEC_CONFIRMED', 'task': tid, 'details': {'revision': task['revision']}}


def op_cancel(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED:
        raise Failure(f'task is already {task["status"]}', 'state')
    previous = task['status']
    task.update(status='cancelled', owner=None)
    return {'type': 'CANCELLED', 'task': tid, 'message': op.get('reason') or None,
            'details': {'previous_status': previous}}


def op_block(state, op, actor, now):
    """Park a task nobody is working on until something outside the board is answered (an open question)."""
    tid, task = get_task(state, op)
    if task['status'] != 'todo' or task['owner'] is not None:
        raise Failure(f'only a to-do task nobody is working on can be blocked (it is {task["status"]})', 'state')
    reason = op.get('reason')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise Failure('block needs a reason (1-500 characters), e.g. the open question it waits on')
    task['status'] = 'blocked'
    task['blocked_reason'] = ' '.join(reason.split())
    return {'type': 'BLOCKED', 'task': tid, 'message': task['blocked_reason']}


def op_unblock(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] != 'blocked' or task['owner'] is not None:
        raise Failure('only a blocked task nobody is working on can be unblocked', 'state')
    task['status'] = 'todo'
    task.pop('blocked_reason', None)
    return {'type': 'UNBLOCKED', 'task': tid, 'message': op.get('reason') or None}


def op_reopen(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] not in CLOSED:
        raise Failure('only done or cancelled tasks can be reopened', 'state')
    previous = task['status']
    task.update(status='todo', owner=None, published_sha=None, pr=None, approved_sha=None, changed_fields=[])
    task['revision'] += 1
    task['flags'] = [f for f in task['flags'] if f['type'] in ('overlap', 'dev_deploy')]
    check_graph(state)
    return {'type': 'REOPENED', 'task': tid, 'message': op.get('reason') or None,
            'details': {'previous_status': previous, 'revision': task['revision']}}


def op_split(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED:
        raise Failure(f'task is {task["status"]}; reopen it before splitting', 'state')
    if task['owner']:
        raise Failure('an agent session owns this task; release it before splitting', 'state')
    parts = op.get('parts')
    if not isinstance(parts, list) or not parts:
        raise Failure('split needs at least one new part')
    created = []
    for index, part in enumerate(parts, 1):
        part = part if isinstance(part, dict) else {'id': part}
        pid = identifier(part.get('id'), 'part id')
        if pid in state['tasks']:
            raise Failure('task already exists: ' + pid, 'conflict')
        child = blank_task(pid, now)
        child.update(title=part.get('title') or f'{task["title"]} (part {index})', description=task['description'],
                     area=task['area'], depends_on=list(task['depends_on']), owns=list(task['owns']),
                     docs=list(task['docs']), assignee=task['assignee'], split_from=tid)
        fields = clean_fields(state, pid, part.get('fields') or {})
        child.update(fields)
        if 'branch' not in fields:
            child['branch'] = template_branch(state, child)
        enforce_rules(state, child)
        state['tasks'][pid] = child
        created.append(pid)
    for oid, other in state['tasks'].items():
        if tid in other['depends_on']:
            other['depends_on'] = [d for d in other['depends_on'] if d != tid] + [p for p in created if p != oid]
            other['revision'] += 1
            if other['owner']:
                other['changed_fields'] = sorted(set(other['changed_fields']) | {'depends_on'})
    task.update(status='cancelled', owner=None, split_into=created)
    check_graph(state)
    return {'type': 'SPLIT', 'task': tid, 'details': {'into': created}}


def op_assign(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED:
        raise Failure(f'task is {task["status"]}', 'state')
    human = identifier(op.get('human') or actor, 'assignee')
    if task['assignee'] == human:
        return None
    previous = task['assignee']
    task['assignee'] = human
    return {'type': 'ASSIGNED', 'task': tid, 'details': {'from': previous, 'to': human}}


def op_unassign(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['assignee'] is None:
        return None
    previous = task['assignee']
    task['assignee'] = None
    return {'type': 'UNASSIGNED', 'task': tid, 'details': {'from': previous}}


def op_claim(state, op, actor, now):
    tid, task = get_task(state, op)
    session = identifier(op.get('session'), 'session')
    owner = task['owner']
    resuming = task['status'] == 'review' and owner is not None and owner['human'] == actor
    if not resuming and (task['status'] not in ('todo', 'blocked') or owner is not None):
        holder = f' by {owner["human"]}/{owner["session"]}' if owner else ''
        raise Failure(f'task is {task["status"]}{holder}; it cannot be claimed', 'state')
    missing = unmet(state, task)
    if missing and not op.get('force'):
        raise Failure('dependencies are not done: ' + ', '.join(missing) + ' (use --force to start anyway)', 'deps')
    task.update(owner={'human': actor, 'session': session}, status='in_progress',
                acked_revision=task['revision'], changed_fields=[])
    task['assignee'] = task['assignee'] or actor
    task['started_at'] = task['started_at'] or now
    details = {'revision': task['revision']}
    if missing:
        details['forced_dependencies'] = missing
    return {'type': 'CLAIMED', 'task': tid, 'session': session, 'details': details}


def op_ack(state, op, actor, now):
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    if task['acked_revision'] == task['revision']:
        return None
    task.update(acked_revision=task['revision'], changed_fields=[])
    return {'type': 'ACKNOWLEDGED', 'task': tid, 'session': session, 'details': {'revision': task['revision']}}


def op_log(state, op, actor, now):
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    kind = op.get('event')
    if kind not in LOG_EVENTS:
        raise Failure('log event must be one of ' + ', '.join(LOG_EVENTS))
    message = op.get('message')
    if not isinstance(message, str) or not message.strip() or len(message) > 2000:
        raise Failure('log message must be 1-2000 characters')
    if task['status'] not in ('in_progress', 'review'):
        raise Failure('task is not active', 'state')
    return {'type': kind, 'task': tid, 'session': session, 'message': ' '.join(message.split())}


def op_release(state, op, actor, now):
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    status = op.get('status') or 'review'
    if status not in ('review', 'blocked', 'todo'):
        raise Failure('release status must be review, blocked or todo')
    if task['status'] != 'in_progress':
        raise Failure('only an in-progress task can be released', 'state')
    if status == 'review' and not task['published_sha']:
        raise Failure('publish a checkpoint before releasing to review', 'state')
    task['status'] = status
    if status != 'review':
        task['owner'] = None
    return {'type': 'RELEASED', 'task': tid, 'session': session, 'message': status}


def op_publish(state, op, actor, now):
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    if task['status'] != 'in_progress':
        raise Failure('claim the task before publishing', 'state')
    sha = op.get('sha')
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise Failure('publication needs a full commit SHA')
    task['published_sha'] = sha
    if op.get('pr'):
        task['pr'] = op['pr']
    return {'type': 'PUBLISHED', 'task': tid, 'session': session,
            'details': {'branch': task['branch'], 'sha': sha, 'pr': task['pr']}}


def op_publish_failed(state, op, actor, now):
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    return {'type': 'PUBLISH_FAILED', 'task': tid, 'session': session,
            'message': op.get('message') or 'checkpoint publication failed'}


def op_approve(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED or not task['published_sha']:
        raise Failure('only a published, open task can be approved', 'state')
    if task['approved_sha'] == task['published_sha']:
        return None
    task['approved_sha'] = task['published_sha']
    return {'type': 'APPROVED', 'task': tid, 'details': {'sha': task['approved_sha']}}


def op_done(state, op, actor, now):
    tid, task = get_task(state, op)
    if task['status'] in CLOSED:
        raise Failure(f'task is already {task["status"]}', 'state')
    if not task['published_sha']:
        raise Failure('only a published task can be marked done', 'state')
    task.update(status='done', owner=None, merged_sha=op.get('sha') or task['published_sha'], changed_fields=[])
    task['flags'] = [f for f in task['flags'] if f['type'] not in ('merge_conflict', 'checks_failed', 'dev_deploy')]
    unlocked = sorted(o for o, other in state['tasks'].items()
                      if tid in other['depends_on'] and other['status'] == 'todo' and not unmet(state, other))
    return {'type': 'INTEGRATED', 'task': tid, 'session': op.get('session'),
            'details': {'merged_sha': task['merged_sha'], 'unlocked': unlocked}}


def op_flag(state, op, actor, now):
    tid, task = get_task(state, op)
    flag = op.get('flag') or {}
    kind = flag.get('type')
    if kind not in ('merge_conflict', 'checks_failed', 'note', 'rule'):
        raise Failure('flag type must be merge_conflict, checks_failed, note or rule')
    rid = None
    if kind == 'rule':
        rid = flag.get('rule')
        if rid not in [r['id'] for r in state['settings']['rules']]:
            raise Failure(f'unknown rule: {rid!r}', 'not_found')
    fid = identifier(flag.get('id') or ('rule-' + rid if rid else kind), 'flag id')
    record = {'id': fid, 'type': kind, 'message': str(flag.get('message') or kind)[:2000],
              'paths': str_list(flag.get('paths') or [], 'paths', 200), 'resolved': False,
              'resolved_by': None, 'resolved_at': None, 'at': now}
    if rid:
        record['rule'] = rid
    task['flags'] = [f for f in task['flags'] if f['id'] != fid] + [record]
    return {'type': 'FLAGGED', 'task': tid, 'session': op.get('session'), 'message': record['message'],
            'details': {'flag': fid, 'kind': kind}}


def op_resolve_flag(state, op, actor, now):
    tid, task = get_task(state, op)
    fid = op.get('flag')
    for flag in task['flags']:
        if flag['id'] == fid:
            if flag['resolved']:
                return None
            flag.update(resolved=True, resolved_by=actor, resolved_at=now)
            if flag['type'] == 'overlap' and flag.get('with') in state['tasks']:
                # An overlap is one situation recorded on both tasks; resolving it clears both sides.
                for mirror in state['tasks'][flag['with']]['flags']:
                    if mirror['type'] == 'overlap' and mirror.get('with') == tid and not mirror['resolved']:
                        mirror.update(resolved=True, resolved_by=actor, resolved_at=now)
            return {'type': 'FLAG_RESOLVED', 'task': tid, 'message': op.get('note') or None,
                    'details': {'flag': fid, 'kind': flag['type']}}
    raise Failure(f'unknown flag {fid!r} on {tid}', 'not_found')


def op_settings(state, op, actor, now):
    values = op.get('values')
    if not isinstance(values, dict) or not values:
        raise Failure('settings needs values')
    settings = state['settings']
    changes = {}
    for key, value in values.items():
        if key == 'merge_policy':
            if value not in MERGE_POLICIES:
                raise Failure('merge_policy must be one of ' + ', '.join(MERGE_POLICIES))
        elif key == 'base':
            if not isinstance(value, str) or value == STATE_BRANCH or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,199}', value):
                raise Failure('invalid base branch')
        elif key == 'check_command':
            if value in ('', None):
                value = None
            elif not isinstance(value, str) or len(value) > 1000:
                raise Failure('check_command must be text')
        elif key == 'stale_minutes':
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 10080:
                raise Failure('stale_minutes must be a whole number of minutes (1-10080)')
        elif key in TEMPLATE_VARS:
            value = check_template(key, value, values.get('base', settings['base']))
        elif key == 'merge_method':
            if value not in MERGE_METHODS:
                raise Failure('merge_method must be one of ' + ', '.join(MERGE_METHODS))
        elif key == 'required_checks':
            value = str_list(value, 'required_checks', 50)
            if any(len(c) > 200 for c in value):
                raise Failure('check names must be at most 200 characters')
        elif key == 'salesforce':
            value = clean_salesforce(state, value)
        else:
            raise Failure('unknown setting: ' + str(key))
        if settings.get(key) != value:
            changes[key] = {'from': settings.get(key), 'to': value}
            settings[key] = value
    if not changes:
        return None
    details = {'changes': changes}
    if 'branch_template' in changes:
        moved = rebranch(state, changes['branch_template']['from'])
        if moved:
            details['rebranched'] = moved
    return {'type': 'SETTINGS_CHANGED', 'details': details}


def op_area_set(state, op, actor, now):
    area = op.get('area') or {}
    aid = identifier(area.get('id'), 'area id')
    label = area.get('label')
    color = area.get('color')
    areas = state['settings']['areas']
    existing = next((a for a in areas if a['id'] == aid), None)
    label = label if label is not None else (existing or {}).get('label') or aid
    color = color if color is not None else (existing or {}).get('color') or '#64748B'
    if not isinstance(label, str) or not label.strip() or len(label) > 60:
        raise Failure('area label must be 1-60 characters')
    if not isinstance(color, str) or not COLOR_RE.fullmatch(color):
        raise Failure('area color must look like #1A2B3C')
    record = {'id': aid, 'label': label.strip(), 'color': color.upper()}
    if existing == record:
        return None
    if existing:
        existing.update(record)
    else:
        areas.append(record)
    return {'type': 'AREA_CHANGED', 'details': {'area': record}}


def op_area_remove(state, op, actor, now):
    aid = op.get('area')
    areas = state['settings']['areas']
    if aid not in [a['id'] for a in areas]:
        raise Failure(f'unknown area: {aid!r}', 'not_found')
    users = sorted(t for t, task in state['tasks'].items() if task['area'] == aid and task['status'] != 'cancelled')
    if users:
        raise Failure('area is still used by: ' + ', '.join(users), 'state')
    mapped = (state['settings'].get('salesforce') or {}).get('area_orgs') or {}
    if aid in mapped:
        raise Failure(f'area is mapped to org {mapped[aid]} in the salesforce settings (area_orgs); remove the mapping first', 'state')
    state['settings']['areas'] = [a for a in areas if a['id'] != aid]
    return {'type': 'AREA_REMOVED', 'details': {'area': aid}}


def op_rule_set(state, op, actor, now):
    """Add a rule or change some of its fields. Never refuses because of existing tasks: they get flags."""
    given = op.get('rule') or {}
    if not isinstance(given, dict):
        raise Failure('rule must be an object')
    rid = identifier(given.get('id'), 'rule id')
    unknown = set(given) - set(RULE_FIELDS) - {'id'}
    if unknown:
        raise Failure('unknown rule fields: ' + ', '.join(sorted(unknown)))
    rules = state['settings']['rules']
    existing = next((r for r in rules if r['id'] == rid), None)
    if existing is None and len(rules) >= 100:
        raise Failure('a project can have at most 100 rules')
    merged = dict(existing or new_rule(rid))
    merged.update({k: v for k, v in given.items() if k != 'id'})
    record = clean_rule(state, merged)
    if existing == record:
        return None
    changes = {k: {'from': (existing or {}).get(k), 'to': record[k]} for k in RULE_FIELDS
               if existing is None or existing[k] != record[k]}
    if existing:
        existing.clear()
        existing.update(record)
    else:
        rules.append(record)
    return {'type': 'RULE_CHANGED', 'details': {'rule': rid, 'created': existing is None, 'changes': changes}}


def op_rule_remove(state, op, actor, now):
    rid = op.get('rule')
    rules = state['settings']['rules']
    existing = next((r for r in rules if r['id'] == rid), None)
    if existing is None:
        raise Failure(f'unknown rule: {rid!r}', 'not_found')
    state['settings']['rules'] = [r for r in rules if r['id'] != rid]
    return {'type': 'RULE_REMOVED', 'details': {'rule': rid, 'was': existing}}


def op_rule_check(state, op, actor, now):
    """Record commit/path rule results for the work on a task branch (sent by publish)."""
    tid, task = get_task(state, op)
    session = require_owner(task, actor, op)
    values = op.get('values') or {}
    if not isinstance(values, dict) or set(values) - {'commit', 'paths'}:
        raise Failure('rule_check values are commit and paths lists')
    values = {k: str_list(v, k, 2000) for k, v in values.items()}
    broken = {rule['id']: (rule, bad) for rule, bad in work_violations(state, task, values)}
    found, cleared = [], []
    kept = []
    for flag in task['flags']:
        rule = next((r for r in state['settings']['rules'] if r['id'] == flag.get('rule')), None)
        if flag['type'] == 'rule' and rule and rule['target'] not in BOARD_TARGETS and rule['target'] in values:
            if rule['id'] not in broken:
                cleared.append(rule['id'])
                continue
            r, bad = broken.pop(rule['id'])
            message = violation_text(r, bad)
            if message != flag['message']:
                flag.update(message=message, paths=bad[:200] if r['target'] == 'paths' else [],
                            resolved=False, resolved_by=None, resolved_at=None)
                found.append(rule['id'])
        kept.append(flag)
    for rid, (rule, bad) in broken.items():
        kept.append({'id': 'rule-' + rid, 'type': 'rule', 'rule': rid, 'message': violation_text(rule, bad),
                     'paths': bad[:200] if rule['target'] == 'paths' else [], 'resolved': False,
                     'resolved_by': None, 'resolved_at': None, 'at': now})
        found.append(rid)
    if not found and not cleared:
        return None
    task['flags'] = kept
    return {'type': 'RULES_CHECKED', 'task': tid, 'session': session,
            'details': {'broken': sorted(found), 'cleared': sorted(cleared)}}


# --- Salesforce POC layer: org settings, deploy lock, deploy records (AyeEye ADR-0005) ----------------
# The board never runs `sf`; the CLI does (`workflow.py sf ...`) and records what happened here.

def default_salesforce():
    return {'orgs': [], 'default_org': None, 'area_orgs': {}, 'prefix': None, 'deploy_lock': 'warn',
            'dev_deploy_hours': 24}


def is_placeholder(alias):
    """An org alias nobody has filled in yet (`<SANDBOX_ALIAS>`, TBD): `sf` commands refuse it."""
    return alias is None or '<' in alias or '>' in alias or alias.upper() in ('TBD', 'TODO')


def check_alias(value, what='org alias'):
    if not isinstance(value, str) or not ALIAS_RE.fullmatch(value):
        raise Failure(f'{what} must be an sf alias or username (1-80 characters, no spaces): {value!r}')
    return value


def clean_salesforce(state, value):
    """Validate the optional `salesforce` settings block. A partial object changes only the keys it names;
    null removes the block (the project is not treated as a Salesforce project)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise Failure('salesforce settings must be an object (or null to remove them)')
    unknown = set(value) - set(SALESFORCE_FIELDS)
    if unknown:
        raise Failure('unknown salesforce settings: ' + ', '.join(sorted(unknown)))
    merged = dict(state['settings'].get('salesforce') or default_salesforce())
    merged.update(value)
    orgs, seen = [], set()
    if not isinstance(merged['orgs'], list) or len(merged['orgs']) > 20:
        raise Failure('salesforce orgs must be a list (max 20)')
    for org in merged['orgs']:
        if not isinstance(org, dict) or set(org) - set(ORG_FIELDS):
            raise Failure('each org is {alias, kind, shared}')
        alias = check_alias(org.get('alias'))
        if alias in seen:
            raise Failure(f'org {alias} is listed twice', 'conflict')
        seen.add(alias)
        kind = org.get('kind') or 'sandbox'
        if kind not in ORG_KINDS:
            raise Failure('org kind must be one of ' + ', '.join(ORG_KINDS))
        shared = org.get('shared', kind == 'sandbox')
        if not isinstance(shared, bool):
            raise Failure('org shared must be true or false')
        orgs.append({'alias': alias, 'kind': kind, 'shared': shared})
    default = merged['default_org']
    if default is not None and default not in seen:
        raise Failure(f'default_org {default!r} is not one of the orgs', 'not_found')
    area_orgs = merged['area_orgs']
    if not isinstance(area_orgs, dict):
        raise Failure('area_orgs maps an area id to an org alias')
    areas = [a['id'] for a in state['settings']['areas']]
    for area, alias in area_orgs.items():
        if area not in areas:
            raise Failure(f'unknown area: {area!r}')
        if alias not in seen:
            raise Failure(f'area_orgs: {alias!r} is not one of the orgs', 'not_found')
    prefix = merged['prefix']
    if prefix in ('', None):
        prefix = None
    elif not isinstance(prefix, str) or not PREFIX_RE.fullmatch(prefix):
        raise Failure('prefix must be 1-20 letters, digits or underscores, starting with a letter (or a <placeholder>)')
    if merged['deploy_lock'] not in DEPLOY_LOCK_POLICIES:
        raise Failure('deploy_lock must be one of ' + ', '.join(DEPLOY_LOCK_POLICIES))
    hours = merged['dev_deploy_hours']
    if not isinstance(hours, int) or isinstance(hours, bool) or not 1 <= hours <= 720:
        raise Failure('dev_deploy_hours must be a whole number of hours (1-720)')
    return {'orgs': orgs, 'default_org': default, 'area_orgs': dict(area_orgs), 'prefix': prefix,
            'deploy_lock': merged['deploy_lock'], 'dev_deploy_hours': hours}


def require_salesforce(state):
    sf = state['settings'].get('salesforce')
    if not sf:
        raise Failure('this board has no Salesforce settings yet; add an org first (workflow.py sf org add <alias>)', 'state')
    return sf


def task_org(state, task):
    """The org a task deploys to: its area's org, else the default org. None when not configured."""
    sf = state['settings'].get('salesforce')
    if not sf:
        return None
    return sf['area_orgs'].get(task.get('area') or '') or sf['default_org']


def known_org(sf, alias):
    alias = sf['default_org'] if alias is None else alias
    if alias is None:
        raise Failure('no org given and no default_org set', 'not_found')
    if alias not in [o['alias'] for o in sf['orgs']]:
        raise Failure(f'unknown org: {alias!r} (add it: workflow.py sf org add {alias})', 'not_found')
    return alias


def org_problem(state, task):
    """Why the org of a task being worked on cannot be used yet, or None."""
    org = task_org(state, task)
    if org is None:
        return 'no org is set for this task; set the salesforce default_org or area_orgs (see the open question about the org)'
    if is_placeholder(org):
        return f'org {org} is still a placeholder; sf commands refuse it until it is a real alias'
    return None


def add_hours(stamp, hours):
    then = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    return (then + dt.timedelta(hours=hours)).astimezone(dt.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def refresh_org_flags(state, now):
    """ORG PLACEHOLDER: a flag on each task being worked on whose org is unset or a placeholder. This checks the
    alias text only: the board cannot tell whether the org exists or whether your sf login works."""
    sf = state['settings'].get('salesforce')
    for task in state['tasks'].values():
        desired = org_problem(state, task) if sf and task['status'] in ('in_progress', 'review') else None
        kept = []
        for flag in task['flags']:
            if flag['type'] != 'org':
                kept.append(flag)
            elif desired:
                if flag['message'] != desired:
                    flag.update(message=desired, resolved=False, resolved_by=None, resolved_at=None)
                kept.append(flag)
                desired = None
        if desired:
            kept.append({'id': 'org', 'type': 'org', 'paths': [], 'message': desired, 'resolved': False,
                         'resolved_by': None, 'resolved_at': None, 'at': now})
        task['flags'] = kept


def optional_task(state, op):
    if op.get('task') in (None, ''):
        return None
    return get_task(state, op)[0]


def optional_session(op):
    return None if op.get('session') in (None, '') else identifier(op.get('session'), 'session')


def clean_scope(value, required=True):
    scope = str_list(value or [], 'scope', 50)
    for item in scope:
        if not SCOPE_RE.fullmatch(item):
            raise Failure(f'scope entries look like "metadata ApexClass:Name", "source-dir path" or "manifest path": {item!r}')
    if required and not scope:
        raise Failure('an explicit scope is required (source-dir, metadata or manifest): source tracking is not reliable in a shared org')
    return scope


def optional_text(value, what, limit=500):
    if value in (None, ''):
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise Failure(f'{what} must be text (max {limit} characters)')
    return ' '.join(value.split()) or None


def op_deploy_lock(state, op, actor, now):
    """Take the deploy lock of an org. One holder at a time, like a claim. Another person's lock can be taken
    over (recorded) unless the deploy_lock policy is block. A courtesy between people using the kit: deploys made
    with plain sf, VS Code or change sets do not see it."""
    sf = require_salesforce(state)
    org = known_org(sf, op.get('org'))
    tid = optional_task(state, op)
    session = optional_session(op)
    scope = clean_scope(op.get('scope'), required=False)
    reason = optional_text(op.get('reason'), 'lock reason')
    held = (state.get('deploy_locks') or {}).get(org)
    took_over = None
    if held and held['human'] != actor:
        since = f' since {held["at"]}' + (f' for {held["task"]}' if held['task'] else '')
        if sf['deploy_lock'] == 'block':
            raise Failure(f'{org} is locked by {held["human"]}{since}; deploy_lock=block does not allow taking it over', 'conflict')
        if not op.get('take_over'):
            raise Failure(f'{org} is locked by {held["human"]}{since}; wait for them, or take it over (--take-over, recorded)', 'conflict')
        took_over = held['human']
    lock = {'org': org, 'human': actor, 'session': session, 'task': tid, 'scope': scope, 'reason': reason, 'at': now}
    state.setdefault('deploy_locks', {})[org] = lock
    details = {'org': org, 'scope': scope, 'renewed': bool(held) and took_over is None, 'took_over': took_over}
    return {'type': 'DEPLOY_LOCKED', 'task': tid, 'session': session, 'message': reason, 'details': details}


def op_deploy_unlock(state, op, actor, now):
    sf = require_salesforce(state)
    org = known_org(sf, op.get('org'))
    locks = state.get('deploy_locks') or {}
    held = locks.get(org)
    if not held:
        return None
    forced = held['human'] != actor
    if forced and not op.get('force'):
        raise Failure(f'{org} is locked by {held["human"]}; only they can release it, or use --force (recorded)', 'forbidden')
    del locks[org]
    if not locks:
        state.pop('deploy_locks', None)
    return {'type': 'DEPLOY_UNLOCKED', 'task': held['task'], 'session': optional_session(op),
            'message': optional_text(op.get('reason'), 'unlock reason'),
            'details': {'org': org, 'holder': held['human'], 'forced': forced}}


def op_deploy_record(state, op, actor, now):
    """Record one deploy or retrieve run by `workflow.py sf` (what, where, from which commit, result).

    Only runs through the kit are recorded. The dev_deploy flag tracks the task, not the org: merging the task clears
    it; cancelling does not (the code may still be in the org), so a person resolves it after reverting."""
    sf = require_salesforce(state)
    org = known_org(sf, op.get('org'))
    kind = op.get('kind') or 'deploy'
    if kind not in DEPLOY_KINDS:
        raise Failure('deploy record kind must be one of ' + ', '.join(DEPLOY_KINDS))
    mode = op.get('mode') if kind == 'deploy' else None
    if kind == 'deploy' and mode not in DEPLOY_MODES:
        raise Failure('deploy mode must be one of ' + ', '.join(DEPLOY_MODES))
    result = op.get('result')
    if result not in DEPLOY_RESULTS:
        raise Failure('deploy result must be one of ' + ', '.join(DEPLOY_RESULTS))
    tid = optional_task(state, op)
    if kind == 'deploy' and mode == 'dev' and tid is None:
        raise Failure('a dev deploy belongs to a task (it must be merged or reverted)')
    branch = op.get('branch')
    if branch is not None and (not isinstance(branch, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,199}', branch)):
        raise Failure('invalid branch name')
    sha = op.get('sha')
    if sha is not None and (not isinstance(sha, str) or not SHA_RE.fullmatch(sha)):
        raise Failure('a deploy record needs a full commit SHA')
    record = {'id': None, 'at': now, 'human': actor, 'session': optional_session(op), 'task': tid, 'kind': kind,
              'mode': mode, 'org': org, 'scope': clean_scope(op.get('scope')),
              'tests': str_list(op.get('tests') or [], 'tests', 50, lambda t: identifier(t, 'test class')),
              'branch': branch, 'sha': sha, 'result': result, 'message': optional_text(op.get('message'), 'deploy message')}
    records = state.setdefault('deploys', [])  # only after every check: a refused record leaves no trace
    record['id'] = f'D-{len(records) + 1:04d}'
    records.append(record)
    if mode == 'dev' and result == 'ok' and state['tasks'][tid]['status'] not in CLOSED:
        task = state['tasks'][tid]
        due = add_hours(now, sf['dev_deploy_hours'])
        task['flags'] = [f for f in task['flags'] if f['id'] != 'dev-deploy'] + [{
            'id': 'dev-deploy', 'type': 'dev_deploy', 'paths': [], 'deploy': record['id'], 'due': due,
            'message': f'dev deploy {record["id"]} to {org} is not merged yet: merge the task, or revert the org and resolve this, by {due}',
            'resolved': False, 'resolved_by': None, 'resolved_at': None, 'at': now}]
    verb = 'retrieved from' if kind == 'retrieve' else f'{mode} deploy to'
    return {'type': 'DEPLOY_RECORDED', 'task': tid, 'session': record['session'],
            'message': f'{verb} {org}: {", ".join(record["scope"])} ({result})',
            'details': {'deploy': record['id'], 'kind': kind, 'mode': mode, 'org': org, 'result': result}}


OPS = {'create': op_create, 'edit': op_edit, 'confirm_spec': op_confirm_spec, 'spec_file': op_spec_file, 'cancel': op_cancel, 'reopen': op_reopen, 'block': op_block, 'unblock': op_unblock, 'split': op_split,
       'assign': op_assign, 'unassign': op_unassign, 'claim': op_claim, 'ack': op_ack, 'log': op_log,
       'release': op_release, 'publish': op_publish, 'publish_failed': op_publish_failed,
       'approve': op_approve, 'done': op_done, 'flag': op_flag, 'resolve_flag': op_resolve_flag,
       'settings': op_settings, 'area_set': op_area_set, 'area_remove': op_area_remove,
       'rule_set': op_rule_set, 'rule_remove': op_rule_remove, 'rule_check': op_rule_check,
       'deploy_lock': op_deploy_lock, 'deploy_unlock': op_deploy_unlock, 'deploy_record': op_deploy_record}


def apply(state, op, actor, now):
    """Apply one operation in place. Returns the event body, or None when nothing changed."""
    if state.get('version') != SCHEMA_VERSION:
        raise Failure('unsupported coordination schema; upgrade the kit', 'unsupported')
    handler = OPS.get(op.get('op'))
    if handler is None:
        raise Failure('unknown operation: ' + str(op.get('op')))
    identifier(actor, 'human')
    normalize_settings(state)
    body = handler(state, op, actor, now)
    if body is None:
        return None
    refresh_overlaps(state, now)
    refresh_rule_flags(state, now)
    refresh_org_flags(state, now)
    for tid in [body.get('task')] + list((body.get('details') or {}).get('into') or []):
        if tid in state['tasks']:
            state['tasks'][tid]['updated_at'] = now
            state['tasks'][tid]['last_event'] = body['type']
    return body



# --- Rule detection from GitHub (pure: parsed API responses and workflow texts in, a proposal out) ------

CI_EVENTS = ('push', 'pull_request', 'pull_request_target')


def yaml_scalar(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        return text[1:-1]
    return text


def yaml_flow_list(text):
    inner = text.strip()[1:-1]
    return [yaml_scalar(x) for x in inner.split(',') if yaml_scalar(x)]


def strip_comment(line):
    quote = None
    for i, c in enumerate(line):
        if quote:
            quote = None if c == quote else quote
        elif c in '"\'':
            quote = c
        elif c == '#' and (i == 0 or line[i - 1] in ' \t'):
            return line[:i].rstrip()
    return line.rstrip()


def workflow_triggers(text):
    """The push/pull_request branch filters of a GitHub Actions workflow, read without a YAML library.
    Returns {event: {'branches': [...] | None, 'branches_ignore': [...] | None}}; raises ValueError for
    forms it does not understand (reported as 'check manually')."""
    lines = [(len(l) - len(l.lstrip(' ')), l.strip()) for l in (strip_comment(x) for x in text.splitlines()) if l.strip()]
    events, i = {}, 0
    while i < len(lines) and not (lines[i][0] == 0 and re.match(r'^["\']?(on|true)["\']?\s*:', lines[i][1])):
        i += 1
    if i == len(lines):
        return events
    value = lines[i][1].split(':', 1)[1].strip()
    if value:
        if value.startswith('['):
            names = yaml_flow_list(value)
        elif value.startswith('{'):
            raise ValueError('inline "on: {...}" is not supported')
        else:
            names = [yaml_scalar(value)]
        return {n: {'branches': None, 'branches_ignore': None} for n in names if n in CI_EVENTS}
    i += 1
    event_indent = None
    while i < len(lines) and lines[i][0] > 0:
        indent, line = lines[i]
        if event_indent is None:
            event_indent = indent
        if indent == event_indent:
            name, _, rest = line.partition(':')
            name, rest = yaml_scalar(name), rest.strip()
            if line.startswith('- '):
                name, rest = yaml_scalar(line[2:]), ''
            current = None
            if name in CI_EVENTS:
                current = events[name] = {'branches': None, 'branches_ignore': None}
                if rest and rest not in ('null', '~', '{}'):
                    raise ValueError(f'inline settings for {name} are not supported')
            i += 1
            while i < len(lines) and lines[i][0] > event_indent:
                key_indent, key_line = lines[i]
                key, _, rest = key_line.partition(':')
                key, rest = yaml_scalar(key), rest.strip()
                i += 1
                if current is None or key not in ('branches', 'branches-ignore'):
                    continue
                if rest.startswith('['):
                    items = yaml_flow_list(rest)
                elif rest:
                    items = [yaml_scalar(rest)]
                else:
                    items = []
                    while i < len(lines) and lines[i][0] >= key_indent and lines[i][1].startswith('- '):
                        items.append(yaml_scalar(lines[i][1][2:]))
                        i += 1
                current['branches' if key == 'branches' else 'branches_ignore'] = items
        else:
            i += 1
    return events


def branch_filter(trigger):
    """A trigger's branch filter as glob patterns (last match wins), or None when every branch passes."""
    if trigger['branches'] is not None:
        return list(trigger['branches'])
    if trigger['branches_ignore'] is not None:
        return ['**'] + ['!' + p.lstrip('!') for p in trigger['branches_ignore']]
    return None


def ruleset_regex(params):
    """GitHub ruleset pattern parameters as (portable regex, expect) or None."""
    op, pattern = params.get('operator'), params.get('pattern') or ''
    if op == 'starts_with':
        regex = '^' + regex_escape(pattern)
    elif op == 'ends_with':
        regex = regex_escape(pattern) + '$'
    elif op == 'contains':
        regex = regex_escape(pattern)
    elif op == 'regex':
        regex = pattern
    else:
        return None
    try:
        check_regex(regex)
    except Failure:
        return None
    return regex, 'no_match' if params.get('negate') else 'match'


def detected_rule(state, rid, label, target, match, patterns, expect, severity, message):
    """A rule record for what GitHub enforces, or None when the kit cannot express it."""
    try:
        return clean_rule(state, {'id': rid, 'label': label, 'target': target, 'match': match, 'patterns': patterns,
                                  'expect': expect, 'severity': severity, 'message': message, 'areas': [],
                                  'source': 'detected'})
    except Failure:
        return None


def detect_rules(state, inputs):
    """Propose settings and rules from what GitHub enforces. inputs (each optional):
    repo: {allow_merge_commit, allow_squash_merge, allow_rebase_merge}
    base_rules: GET /repos/{o}/{r}/rules/branches/{base}
    rulesets: [GET /repos/{o}/{r}/rulesets/{id}]
    protection: GET /repos/{o}/{r}/branches/{base}/protection
    workflows: [{path, text}]
    unavailable: [{source, reason}]
    Returns {ops, findings, stale}; applying ops is an ordinary settings/rule_set change."""
    normalize_settings(state)
    settings = state['settings']
    base = settings['base']
    findings, rules = [], []
    note = lambda level, message: findings.append({'level': level, 'message': message})
    for gap in inputs.get('unavailable') or []:
        note('info', f'could not read {gap.get("source")} ({gap.get("reason")}); check it manually')
    base_rules = inputs.get('base_rules') or []
    protection = inputs.get('protection') or {}

    # Required checks: rulesets on the base branch plus classic branch protection.
    checks = set()
    for rule in base_rules:
        if rule.get('type') == 'required_status_checks':
            checks |= {c['context'] for c in (rule.get('parameters') or {}).get('required_status_checks') or [] if c.get('context')}
    classic = protection.get('required_status_checks') or {}
    checks |= set(classic.get('contexts') or []) | {c['context'] for c in classic.get('checks') or [] if c.get('context')}
    proposed = {}
    if checks and sorted(checks) != sorted(settings['required_checks']):
        proposed['required_checks'] = sorted(checks)

    # Merge method: what the repository allows, narrowed by rulesets and linear history.
    repo = inputs.get('repo')
    allowed = None
    if repo:
        allowed = [m for m, key in (('merge', 'allow_merge_commit'), ('squash', 'allow_squash_merge'),
                                    ('rebase', 'allow_rebase_merge')) if repo.get(key, True)]
    for rule in base_rules:
        params = rule.get('parameters') or {}
        if rule.get('type') == 'pull_request' and params.get('allowed_merge_methods'):
            allowed = [m for m in (MERGE_METHODS if allowed is None else allowed) if m in params['allowed_merge_methods']]
        if rule.get('type') == 'pull_request' and (params.get('required_approving_review_count') or 0) > 0:
            note('warn', f'{base} requires {params["required_approving_review_count"]} approving review(s) on GitHub; '
                 'agent merges wait for them (merge_policy=approval shows this on the board)')
    linear = any(r.get('type') == 'required_linear_history' for r in base_rules) or \
        (protection.get('required_linear_history') or {}).get('enabled')
    if linear:
        allowed = [m for m in (MERGE_METHODS if allowed is None else allowed) if m != 'merge']
    reviews = (protection.get('required_pull_request_reviews') or {}).get('required_approving_review_count') or 0
    if reviews:
        note('warn', f'{base} branch protection requires {reviews} approving review(s); agent merges wait for them')
    if allowed is not None:
        if not allowed:
            note('warn', 'no merge method is allowed on this repository; merges will fail')
        elif settings['merge_method'] not in allowed:
            proposed['merge_method'] = next(m for m in ('squash', 'rebase', 'merge') if m in allowed)

    # Commit message patterns on the base branch.
    for n, rule in enumerate(r for r in base_rules if r.get('type') == 'commit_message_pattern'):
        params = rule.get('parameters') or {}
        converted = ruleset_regex(params)
        if converted is None:
            note('warn', f'commit message rule "{params.get("name") or params.get("pattern")}" uses syntax the kit '
                 'cannot check; check commits manually')
            continue
        rule = detected_rule(state, f'commit-message-{n + 1}', (params.get('name') or 'Commit message format')[:100],
                             'commit', 'regex', [converted[0]], converted[1], 'block',
                             f'GitHub ruleset on {base} enforces this')
        if rule:
            rules.append(rule)
        else:
            note('warn', f'commit message rule "{params.get("name") or params.get("pattern")}" cannot be checked by the kit; check commits manually')

    # Branch name patterns from rulesets that target every branch.
    n = 0
    for ruleset in inputs.get('rulesets') or []:
        include = (((ruleset.get('conditions') or {}).get('ref_name') or {}).get('include') or [])
        if ruleset.get('target', 'branch') != 'branch' or ruleset.get('enforcement') != 'active':
            continue
        for rule in ruleset.get('rules') or []:
            if rule.get('type') != 'branch_name_pattern':
                continue
            params = rule.get('parameters') or {}
            converted = ruleset_regex(params)
            if '~ALL' not in include:
                note('info', f'ruleset "{ruleset.get("name")}" has a branch name rule for some branches only; check it manually')
                continue
            if converted is None:
                note('info', f'ruleset "{ruleset.get("name")}" has a branch name rule the kit cannot check; check it manually')
                continue
            rule = detected_rule(state, f'branch-name-{n + 1}', (params.get('name') or f'Branch names ({ruleset.get("name")})')[:100],
                                 'branch', 'regex', [converted[0]], converted[1], 'block',
                                 f'GitHub ruleset "{ruleset.get("name")}" rejects other branch names')
            if rule:
                n += 1
                rules.append(rule)
            else:
                note('info', f'ruleset "{ruleset.get("name")}" has a branch name rule the kit cannot check; check it manually')

    # Actions triggers: pull_request filters the base branch; push filters the task branch itself.
    pr_ok, push_only = False, []
    for workflow in inputs.get('workflows') or []:
        path = workflow.get('path') or 'workflow'
        try:
            triggers = workflow_triggers(workflow.get('text') or '')
        except ValueError as exc:
            note('info', f'{path}: {exc}; check its triggers manually')
            continue
        if not triggers:
            continue
        pr_runs = False
        for event in ('pull_request', 'pull_request_target'):
            if event in triggers:
                patterns = branch_filter(triggers[event])
                if patterns is None or globs_match(patterns, base):
                    pr_runs = True
                else:
                    note('warn', f'{path}: {event} does not run for pull requests into {base} (filter: {", ".join(patterns)})')
        if pr_runs:
            pr_ok = True
        elif 'push' in triggers:
            patterns = branch_filter(triggers['push'])
            if patterns is not None:
                push_only.append((path, patterns))
    if not pr_ok:
        for path, patterns in push_only:
            stem = re.sub(r'[^A-Za-z0-9._-]+', '-', path.rsplit('/', 1)[-1].rsplit('.', 1)[0]).strip('-')[:90] or 'ci'
            rule = detected_rule(state, 'ci-' + stem, f'{path} runs on these branches'[:100], 'branch', 'glob',
                                 patterns, 'match', 'warn',
                                 f'{path} only runs on pushes to matching branches, so other task branches get no checks'[:300])
            if rule and rule['id'] not in [r['id'] for r in rules]:
                rules.append(rule)
            elif not rule:
                note('info', f'{path}: its push branch filter ({", ".join(patterns) or "none"}) cannot be checked; check it manually')
    elif push_only:
        note('info', 'pull request workflows run for every task branch; push-only branch filters do not need a rule')

    # Which open tasks would be flagged, and whether new branches would comply.
    branch_rules = [r for r in rules if r['target'] == 'branch']
    sample = lambda t: render(t, {'id': 'example', 'area': 'web', 'title': 'Example'})
    template = settings['branch_template']
    if not all(rule_passes(r, sample(template)) for r in branch_rules):
        for rule in branch_rules:
            for p in rule['patterns'] if rule['match'] == 'glob' else []:
                if re.fullmatch(r'[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*/\*\*?', p):
                    fix = p.rsplit('/', 1)[0] + '/{id}'
                    try:
                        check_template('branch_template', fix, base)
                    except Failure:
                        continue
                    if all(rule_passes(r, sample(fix)) for r in branch_rules):
                        proposed['branch_template'] = template = fix
                        note('info', f'proposing branch_template={fix} so new task branches follow the branch rules '
                             '(tasks not started yet move with it)')
                        break
            if template != settings['branch_template']:
                break
    for rule in branch_rules:
        off = sorted(t['id'] for t in state['tasks'].values()
                     if t['status'] not in CLOSED and (t['started_at'] or t['published_sha'])
                     and not rule_passes(rule, t['branch']))
        if off:
            note('warn', f'{len(off)} started task(s) are on branches that break "{rule["label"]}": {", ".join(off[:10])}')
        if not rule_passes(rule, sample(template)):
            note('warn', f'the branch template {template} makes branches like {sample(template)} that break '
                 f'"{rule["label"]}"; change branch_template')
    ops = []
    if proposed:
        ops.append({'op': 'settings', 'values': proposed})
    current = {r['id']: r for r in settings['rules']}
    for rule in rules:
        if current.get(rule['id']) != rule:
            ops.append({'op': 'rule_set', 'rule': rule})
    found = {r['id'] for r in rules}
    stale = sorted(r['id'] for r in settings['rules'] if r['source'] == 'detected' and r['id'] not in found)
    for rid in stale:
        note('info', f'rule {rid} was detected earlier but GitHub no longer shows it; remove it if it is obsolete')
    if not ops and not findings:
        note('info', 'the board already matches what GitHub enforces')
    return {'ops': ops, 'findings': findings, 'stale': stale}


def migrate_v1(old, base, seeds, now):
    state = new_state(base)
    for tid, spec in old.get('tasks', {}).items():
        task = blank_task(tid, now)
        seed = seeds.get(tid, {})
        for key in ('title', 'description', 'acceptance', 'docs', 'area'):
            if key in seed:
                task[key] = seed[key]
        if task['area'] not in [a['id'] for a in state['settings']['areas']]:
            task['area'] = None
        task.update(branch=spec['branch'], depends_on=list(spec.get('depends_on', [])),
                    owns=list(spec.get('owns', [])), status=spec.get('status', 'todo'),
                    owner=spec.get('owner'), published_sha=spec.get('published_sha'),
                    last_event=spec.get('last_event'), updated_at=spec.get('updated_at') or now)
        if task['owner']:
            task['acked_revision'] = 1
            task['started_at'] = task['updated_at']
        state['tasks'][tid] = task
    refresh_overlaps(state, now)
    return state


# ---------------------------------------------------------------------------------------------------
# Git plumbing
# ---------------------------------------------------------------------------------------------------

def run(*args, cwd=None, check=True, show_error=False):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if check and result.returncode:
        detail = ''
        if show_error:
            detail = ': ' + ' '.join((result.stderr or result.stdout).split())[:500]
        # Git stderr can include remote URLs; it is only shown for gh merge/PR commands.
        raise Failure(f'{args[0]} {args[1] if len(args) > 1 else ""} failed{detail}; check authentication, '
                      'permissions and repository configuration', 'git')
    return result


def git(*args, **kwargs):
    return run('git', *args, **kwargs)


def config(key, default=''):
    result = git('config', '--get', 'workflow.' + key, check=False)
    return result.stdout.strip() if result.returncode == 0 else default


def set_config(key, value):
    git('config', '--local', 'workflow.' + key, value)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def root():
    common = Path(git('rev-parse', '--git-common-dir').stdout.strip()).resolve()
    return common.parent


def common_dir():
    return Path(git('rev-parse', '--git-common-dir').stdout.strip()).resolve()


def mode():
    return config('mode') or None


def target_url(team=None):
    """Where workflow-state lives: this repository (local mode) or the shared remote (team mode)."""
    team = (mode() == 'team') if team is None else team
    if team:
        return git('remote', 'get-url', config('remote', 'origin')).stdout.strip()
    return 'file://' + str(common_dir())


def github_repo(url):
    match = re.fullmatch(r'(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+/[^/]+?)(?:\.git)?/?', url)
    return match.group(1) if match else None


def event_filename(record):
    stamp = record['at'].replace('-', '').replace(':', '').replace('.', '')
    return f'events/{stamp}-{record["id"]}.json'


def transaction(mutator=None, allow_create=False, url=None, accept_versions=(SCHEMA_VERSION,)):
    """Read (and optionally change) workflow-state with fast-forward-only pushes and bounded retries."""
    url = url or target_url()
    ref = 'refs/heads/' + STATE_BRANCH
    with tempfile.TemporaryDirectory(prefix='workflow-state-') as scratch:
        for attempt in range(12):
            # A fresh repository per attempt: nothing from a rejected attempt can leak into the next one.
            directory = str(Path(scratch) / f'attempt-{attempt}')
            git('init', '-q', directory)
            git('config', 'user.name', 'Workflow coordination', cwd=directory)
            git('config', 'user.email', 'workflow@localhost', cwd=directory)
            remote_ref = git('ls-remote', '--exit-code', url, ref, cwd=directory, check=False)
            if remote_ref.returncode not in (0, 2):
                raise Failure('cannot reach the coordination repository; nothing was changed', 'offline')
            if remote_ref.returncode == 0:
                git('fetch', '-q', '--depth=1', url, ref, cwd=directory)
                git('checkout', '-q', '-B', 'state', 'FETCH_HEAD', cwd=directory)
                path = Path(directory) / 'state.json'
                if not path.exists():
                    raise Failure('workflow-state exists but has no state.json; refusing to overwrite')
                state = normalize_settings(json.loads(path.read_text()))
                if state.get('version') not in accept_versions:
                    if state.get('version') == 1:
                        raise Failure('this repository uses kit v1 coordination; run: python3 scripts/workflow.py migrate', 'unsupported')
                    raise Failure('unsupported coordination schema; upgrade the kit', 'unsupported')
            else:
                if not allow_create:
                    raise Failure('coordination is not initialized; run: python3 scripts/workflow.py init', 'not_initialized')
                git('symbolic-ref', 'HEAD', 'refs/heads/state', cwd=directory)
                state = None
            if mutator is None:
                return state
            record, result = mutator(state)
            if record is None:
                return result
            new = record.pop('_state', None) or state
            Path(directory, 'state.json').write_text(json.dumps(new, indent=2, sort_keys=True) + '\n')
            name = event_filename(record)
            Path(directory, 'events').mkdir(exist_ok=True)
            Path(directory, name).write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
            git('add', 'state.json', name, cwd=directory)
            git('commit', '-q', '-m', f'workflow: {record["type"]} {record.get("task") or ""}'.strip(), cwd=directory)
            pushed = git('push', '-q', url, 'HEAD:' + ref, cwd=directory, check=False)
            if pushed.returncode == 0:
                return result
            # A lost response may mean the push landed. Look for this exact event before retrying.
            if git('fetch', '-q', '--depth=1', url, ref, cwd=directory, check=False).returncode == 0:
                if git('cat-file', '-e', 'FETCH_HEAD:' + name, cwd=directory, check=False).returncode == 0:
                    return result
            time.sleep(min(0.05 * (attempt + 1), 0.5))
        raise Failure('coordination update could not be published after retries; run the command again', 'retry')


def human():
    value = config('human')
    if value:
        return value
    raise Failure('set your identity: python3 scripts/workflow.py init --human <github-login>')


def guess_human():
    if mode() == 'team':
        result = run('gh', 'api', 'user', '--jq', '.login', check=False) if have('gh') else None
        if result is not None and result.returncode == 0 and ID_RE.fullmatch(result.stdout.strip()):
            return result.stdout.strip()
    email = git('config', '--get', 'user.email', check=False).stdout.strip()
    name = git('config', '--get', 'user.name', check=False).stdout.strip()
    for candidate in (email.split('@')[0], re.sub(r'[^A-Za-z0-9._-]+', '-', name).strip('-')):
        if candidate and ID_RE.fullmatch(candidate):
            return candidate
    return 'me'


def have(program):
    try:
        subprocess.run([program, '--version'], capture_output=True)
        return True
    except OSError:
        return False


def commit_op(op, origin='cli', url=None):
    """Run one pure operation inside a transaction. Returns (event record or None, task, state)."""
    actor = human()

    def mutate(state):
        at = now()
        body = apply(state, op, actor, at)
        if body is None:
            return None, (None, state['tasks'].get(op.get('task')), state)
        record = {'id': str(uuid.uuid4()), 'at': at, 'human': actor, 'origin': origin,
                  'type': body['type'], 'task': body.get('task'), 'session': body.get('session'),
                  'message': body.get('message'), 'details': body.get('details') or {}}
        return record, (record, state['tasks'].get(record['task']) if record['task'] else None, state)

    return transaction(mutate, url=url)


# ---------------------------------------------------------------------------------------------------
# Task files (optional seed input) and human-readable output
# ---------------------------------------------------------------------------------------------------

def read_task_files():
    seeds = {}
    directory = root() / 'coordination/tasks'
    if not directory.exists():
        return seeds
    for file in sorted(directory.glob('*.md')):
        if file.name.startswith('_'):
            continue
        text = file.read_text()
        if not text.startswith('---\n') or text.count('---') < 2:
            print(f'note: skipped {file.name} (no front matter)', file=sys.stderr)
            continue
        front, body = text[4:].split('\n---', 1)

        def field(name):
            m = re.search(r'^' + name + r':[ \t]*(.*)$', front, re.M)
            return clean_scalar(m.group(1)) if m else ''

        def block(name):
            m = re.search(r'^' + name + r':[ \t]*\n((?:[ \t]+- .*(?:\n|$))+)', front, re.M)
            return [clean_scalar(line.strip()[2:]) for line in m.group(1).splitlines()] if m else []

        tid = field('id') or file.stem
        if not ID_RE.fullmatch(tid):
            print(f'note: skipped {file.name} (fill in its id first)', file=sys.stderr)
            continue
        seed = {'id': tid}
        heading = re.search(r'^# (.+)$', body, re.M)
        seed['title'] = field('title') or (heading.group(1).strip() if heading else tid)
        if field('area'):
            seed['area'] = field('area')
        branch = field('branch')
        if branch and '<' not in branch:
            seed['branch'] = branch  # otherwise the board's branch_template names it
        deps = field('depends_on') or '[]'
        seed['depends_on'] = [d.strip() for d in deps.strip('[]').split(',') if d.strip() and ID_RE.fullmatch(d.strip())]
        seed['owns'] = [p for p in block('owns') if p and '<' not in p and not p.startswith('/') and '..' not in p.split('/')]
        seed['docs'] = block('docs') or section_list(body, 'Docs to read first', docs=True)
        seed['acceptance'] = section_list(body, 'Acceptance criteria')
        intro = re.sub(r'<!--.*?-->', '', body.split('\n## ', 1)[0], flags=re.S)
        intro = re.sub(r'^# .+$', '', intro, count=1, flags=re.M).strip()
        seed['description'] = '' if '<' in intro and '>' in intro else intro
        seeds[tid] = seed
    return seeds


def clean_scalar(value):
    value = re.sub(r'\s+#.*$', '', value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        value = value[1:-1]
    return value.strip()


def section_list(body, title, docs=False):
    m = re.search(r'^## ' + re.escape(title) + r'\s*\n(.*?)(?=^## |\Z)', body, re.M | re.S)
    if not m:
        return []
    out = []
    for line in m.group(1).splitlines():
        item = re.match(r'^\s*[-*]\s+(?:\[[ xX]\]\s+)?(.*\S)', line)
        if not item or '<' in item.group(1):
            continue
        text = item.group(1)
        if docs:
            tick = re.search(r'`([^`]+)`', text)
            text = tick.group(1) if tick else text.split(' (')[0].strip()
            if text.startswith('/') or '..' in text.split('/'):
                continue
        out.append(text)
    return out


def spec_hash(seed):
    spec = {k: seed.get(k) for k in SPEC_FIELDS if k in seed}
    return hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]


def spec_gaps(task):
    """What a task still needs before an agent can work on it without guessing."""
    gaps = []
    if len((task.get('description') or '').strip()) < 20:
        gaps.append('description')
    if not task.get('acceptance'):
        gaps.append('acceptance criteria')
    if not task.get('owns'):
        gaps.append('owned paths')
    return gaps


def underspec_notice(task, session=None):
    gaps = spec_gaps(task)
    if not gaps or task['status'] in CLOSED:
        return False
    who = session or (task.get('owner') or {}).get('session') or '<session>'
    print(f'\nUNDERSPECIFIED: {task["id"]} is missing {", ".join(gaps)}. Do not guess the scope: ask your human, or '
          f'draft it so they can review it:\n  python3 scripts/workflow.py task edit {task["id"]} --draft --session {who} '
          f'--description "..." --acceptance "..." --owns "..."\nThen log a NOTE saying what you assumed.')
    return True


def spec_file_drift(task):
    """Fields where coordination/tasks/<id>.md was changed after the board last accounted for it."""
    seed = read_task_files().get(task['id'])
    baseline = task.get('file_sha')
    if not seed or not baseline or spec_hash(seed) == baseline:
        return []
    return [k for k in SPEC_FIELDS if k in seed and seed[k] not in ('', None) and seed[k] != task[k]]


def drift_notice(task):
    fields = spec_file_drift(task)
    if not fields:
        return False
    tid = task['id']
    print(f'\nSPEC FILE DIFFERS: coordination/tasks/{tid}.md changed outside the board ({", ".join(fields)}). '
          f'The board is the source of truth.\n  use the file:      python3 scripts/workflow.py task adopt {tid}'
          f'\n  keep the board:    python3 scripts/workflow.py task adopt {tid} --keep-board')
    if not any(f['id'] == 'spec-file-drift' and not f['resolved'] for f in task['flags']):
        commit_op({'op': 'flag', 'task': tid, 'flag': {
            'id': 'spec-file-drift', 'type': 'note',
            'message': f'coordination/tasks/{tid}.md differs from the board ({", ".join(fields)}). Adopt the file or keep the board.'}})
    return True


def cmd_adopt(args):
    state = transaction()
    tid, task = get_task(state, {'task': args.id})
    seed = read_task_files().get(tid)
    if not seed:
        raise Failure(f'no task file found for {tid} in coordination/tasks', 'not_found')
    if not args.keep_board:
        fields = seed_to_op(seed, state)
        if task['started_at'] or task['published_sha']:
            fields.pop('branch', None)
        if not fields.get('description'):
            fields.pop('description', None)
        fields = {k: v for k, v in fields.items() if task[k] != v}
        if fields:
            commit_op({'op': 'edit', 'task': tid, 'fields': fields, 'session': args.session})
    commit_op({'op': 'spec_file', 'task': tid, 'sha': spec_hash(seed), 'adopted': not args.keep_board, 'session': args.session})
    state = transaction()
    task = state['tasks'][tid]
    if any(f['id'] == 'spec-file-drift' and not f['resolved'] for f in task['flags']):
        commit_op({'op': 'resolve_flag', 'task': tid, 'flag': 'spec-file-drift',
                   'note': 'kept the board version' if args.keep_board else 'adopted the file'})
    print(('kept the board spec for ' if args.keep_board else 'adopted the file spec for ') + tid)


def cmd_check(args):
    """Cheap pre-commit check for agents: exit 3 if the spec needs attention."""
    state = transaction()
    tid, task = get_task(state, {'task': args.task})
    problems = [spec_notice(task, args.session), drift_notice(task), underspec_notice(task, args.session),
                rule_notices(state, task)]
    if any(problems):
        sys.exit(3)
    print(f'ok: {tid} spec unchanged (revision {task["revision"]})')


def seed_to_op(seed, state):
    fields = {k: v for k, v in seed.items() if k in SPEC_FIELDS}
    if fields.get('area') not in [a['id'] for a in state['settings']['areas']]:
        fields.pop('area', None)
    fields['depends_on'] = [d for d in fields.get('depends_on', [])]
    return fields


def ago(stamp):
    if not stamp:
        return '-'
    try:
        then = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except ValueError:
        return stamp
    seconds = int((dt.datetime.now(dt.timezone.utc) - then).total_seconds())
    for unit, size in (('d', 86400), ('h', 3600), ('m', 60)):
        if seconds >= size:
            return f'{seconds // size}{unit} ago'
    return 'just now'


def spec_notice(task, session=None):
    if not task or not task.get('owner') or task['revision'] <= task['acked_revision']:
        return False
    if session and task['owner'].get('session') != session:
        return False
    fields = ', '.join(task.get('changed_fields') or []) or 'specification'
    print(f'\nSPEC CHANGED: {task["id"]} is now revision {task["revision"]} (you started on {task["acked_revision"]}). '
          f'Changed: {fields}.\nRead it with: python3 scripts/workflow.py context {task["id"]}\n'
          f'Then adapt and confirm with: python3 scripts/workflow.py ack {task["id"]} {task["owner"]["session"]}')
    return True


def print_flags(task):
    for flag in task.get('flags', []):
        if not flag['resolved']:
            paths = (' [' + '; '.join(flag['paths']) + ']') if flag.get('paths') else ''
            print(f'FLAG {flag["id"]}: {flag["message"]}{paths}')


def show_context(state, tid):
    task = state['tasks'].get(tid)
    if task is None:
        raise Failure('unknown task: ' + tid, 'not_found')
    areas = {a['id']: a['label'] for a in state['settings']['areas']}
    print(f'# {task["title"]}  ({tid}, revision {task["revision"]})')
    print(f'status: {task["status"]}   area: {areas.get(task["area"], "-")}   branch: {task["branch"]}')
    print(f'assignee: {task["assignee"] or "-"}   owner: ' + (f'{task["owner"]["human"]}/{task["owner"]["session"]}' if task['owner'] else '-'))
    if task['depends_on']:
        print('depends on: ' + ', '.join(f'{d} ({state["tasks"][d]["status"]})' for d in task['depends_on']))
    if task['description']:
        print('\n' + task['description'].strip())
    for title, key in (('Acceptance criteria', 'acceptance'), ('Owns (edit only these paths)', 'owns'), ('Docs to read first', 'docs')):
        if task[key]:
            print(f'\n## {title}')
            for item in task[key]:
                print('- ' + item)
    if task['published_sha']:
        print(f'\npublished: {task["published_sha"]}' + (f'  PR: {task["pr"]["url"]}' if task['pr'] else ''))
    print(f'merge policy: {state["settings"]["merge_policy"]}')
    print_repo_rules(state, task)
    print_salesforce(state, task)
    print_flags(task)
    spec_notice(task)
    if task.get('spec_draft'):
        print('\nNOTE: this spec was drafted by an agent and has not been reviewed by a human yet.')
    underspec_notice(task)
    drift_notice(task)


def print_salesforce(state, task):
    """The org an agent works against and how to deploy to it (only on boards with Salesforce settings)."""
    sf = state['settings'].get('salesforce')
    if not sf:
        return
    org = task_org(state, task)
    print('\n## Salesforce org')
    note = ' (PLACEHOLDER: sf commands refuse it until it is a real alias)' if org and is_placeholder(org) else ''
    print(f'- target org: {org or "not set"}{note}   deploy lock: {sf["deploy_lock"]}')
    lock = (state.get('deploy_locks') or {}).get(org) if org else None
    if lock:
        print(f'- LOCKED by {lock["human"]} since {lock["at"]}' + (f' ({lock["task"]})' if lock['task'] else ''))
    print('- always give an explicit scope (--metadata Type:Name, --source-dir path or --manifest file)')
    print('- check only: python3 scripts/workflow.py sf validate --metadata Type:Name [--tests TestClass]')
    print(f'- before merge: python3 scripts/workflow.py sf deploy --dev --metadata Type:Name (merge or revert within '
          f'{sf["dev_deploy_hours"]} hours)')
    print(f'- official deploys run only from {state["settings"]["base"]}, clean and up to date: workflow.py sf deploy ...')
    print('- org UI changes: python3 scripts/workflow.py sf retrieve --metadata Type:Name, and commit them the same day '
          '(a written rule: the board cannot see changes made in the org)')
    print('- deploy only through workflow.py sf: the lock and the deploy log do not see plain sf, VS Code or change sets')
    if sf['prefix']:
        print(f'- name new metadata with the prefix {sf["prefix"]}')


def print_repo_rules(state, task=None):
    """What an agent must follow on this project, so it gets it right before publish checks it."""
    s = state['settings']
    rules = [r for r in s['rules'] if task is None or rule_applies(r, task)]
    defaults = (s['pr_title_template'] == '{title}' and s['merge_method'] == 'merge' and not s['required_checks'])
    if not rules and defaults:
        return
    print('\n## Repo rules (follow these; publish and merge check them)')
    if task is not None:
        print(f'- branch: {task["branch"]}   PR title: {render(s["pr_title_template"], task)}')
    print(f'- merge method: {s["merge_method"]}' + (f'   required checks: {", ".join(s["required_checks"])}' if s['required_checks'] else ''))
    for rule in rules:
        print('- ' + describe_rule(rule))


def rule_notices(state, task):
    """Print unresolved rule flags. Returns True when one of them is from a blocking rule."""
    blocking = False
    severity = {r['id']: r['severity'] for r in state['settings']['rules']}
    for flag in task['flags']:
        if flag['type'] == 'rule' and not flag['resolved']:
            level = severity.get(flag.get('rule'), 'warn')
            blocking = blocking or level == 'block'
            print(f'\nRULE ({level}): {flag["message"]}')
    return blocking


def show_rules(state):
    s = state['settings']
    print(f'branch_template={s["branch_template"]}\npr_title_template={s["pr_title_template"]}')
    print(f'merge_method={s["merge_method"]}\nrequired_checks={",".join(s["required_checks"])}')
    if not s['rules']:
        print('no rules yet (add one: workflow.py rules add <id> --target branch --pattern "feature/**")')
    for rule in s['rules']:
        print(f'{rule["id"]:<20} ' + describe_rule(rule) + ('  (detected)' if rule['source'] == 'detected' else ''))


def cmd_rules_check(args):
    """Every open task against the rules (and the current branch's commits when it is a task branch)."""
    state = transaction()
    tasks = [get_task(state, {'task': args.task})[1]] if args.task else [
        t for t in state['tasks'].values() if t['status'] not in CLOSED]
    problems, blocking = 0, False
    current = git('symbolic-ref', '--short', '-q', 'HEAD', check=False).stdout.strip()
    for task in sorted(tasks, key=lambda t: t['id']):
        found = [(r, v) for r, v in task_violations(state, task)]
        if task['branch'] == current:
            values = work_values(state)
            if values:
                found += work_violations(state, task, values)
        for rule, values in found:
            problems += 1
            blocking = blocking or rule['severity'] == 'block'
            print(f'{task["id"]}: [{rule["severity"]}] ' + violation_text(rule, values))
    if not problems:
        print(f'ok: {len(tasks)} open task(s) follow the {len(state["settings"]["rules"])} rule(s)')
    if blocking:
        sys.exit(3)


def gh_json(path):
    """GET a GitHub API path through gh. Returns (data, None) or (None, reason)."""
    result = run('gh', 'api', '-H', 'Accept: application/vnd.github+json', path, check=False)
    if result.returncode == 0:
        try:
            return json.loads(result.stdout or 'null'), None
        except ValueError:
            return None, 'unreadable response'
    text = (result.stderr or result.stdout or '').lower()
    if '404' in text or 'not found' in text:
        return None, 'not found or no access'
    if '403' in text:
        return None, 'needs admin access'
    return None, 'request failed'


def gather_rule_inputs(state):
    """Read what GitHub enforces for this repository (read-only)."""
    url = target_url(True) if git('remote', 'get-url', config('remote', 'origin'), check=False).returncode == 0 else ''
    repo = github_repo(url)
    if not repo:
        raise Failure('rules detect needs a GitHub remote (origin)', 'invalid')
    if not have('gh'):
        raise Failure('rules detect uses the GitHub CLI (gh); install it and run gh auth login', 'invalid')
    base = state['settings']['base']
    inputs = {'unavailable': [], 'workflows': [], 'rulesets': []}
    gaps = inputs['unavailable']
    inputs['repo'], reason = gh_json(f'repos/{repo}')
    if reason:
        gaps.append({'source': 'repository settings', 'reason': reason})
    inputs['base_rules'], reason = gh_json(f'repos/{repo}/rules/branches/{base}')
    if reason:
        gaps.append({'source': f'rulesets for {base}', 'reason': reason})
    inputs['protection'], reason = gh_json(f'repos/{repo}/branches/{base}/protection')
    if reason and reason != 'not found or no access':
        gaps.append({'source': f'branch protection for {base}', 'reason': reason})
    listed, reason = gh_json(f'repos/{repo}/rulesets?per_page=100')
    if reason:
        gaps.append({'source': 'repository rulesets', 'reason': reason})
    for item in listed or []:
        full, _ = gh_json(f'repos/{repo}/rulesets/{item["id"]}')
        if full:
            inputs['rulesets'].append(full)
    files, reason = gh_json(f'repos/{repo}/contents/.github/workflows?ref={base}')
    for file in files or []:
        if isinstance(file, dict) and file.get('name', '').endswith(('.yml', '.yaml')):
            text = run('gh', 'api', '-H', 'Accept: application/vnd.github.raw', file['url'], check=False)
            if text.returncode == 0:
                inputs['workflows'].append({'path': file['path'], 'text': text.stdout})
    return inputs


def cmd_rules_detect(args):
    state = transaction()
    result = detect_rules(state, gather_rule_inputs(state))
    if args.json:
        print(json.dumps(result))
        return
    for finding in result['findings']:
        print(f'{finding["level"]}: {finding["message"]}')
    if not result['ops']:
        print('no changes to propose')
        return
    print('\nproposed changes:')
    for op in result['ops']:
        if op['op'] == 'settings':
            for key, value in op['values'].items():
                print(f'  set {key}={",".join(value) if isinstance(value, list) else value}')
        else:
            print('  rule ' + op['rule']['id'] + ': ' + describe_rule(op['rule']))
    if not args.apply:
        print('\nnothing was changed; run again with --apply to save these to the board')
        return
    for op in result['ops']:
        commit_op(op)
    print('\napplied; open tasks that break a rule are flagged on the board')


def show_board(state):
    areas = {a['id']: a['label'] for a in state['settings']['areas']}
    for status in STATUSES:
        rows = [t for t in state['tasks'].values() if t['status'] == status]
        if not rows or status == 'cancelled':
            continue
        print(f'\n{status.upper().replace("_", " ")} ({len(rows)})')
        for t in sorted(rows, key=lambda t: t['id']):
            who = t['owner']['human'] + '/' + t['owner']['session'] if t['owner'] else (t['assignee'] or '-')
            marks = []
            if status == 'todo' and unmet(state, t):
                marks.append('waits on ' + ','.join(unmet(state, t)))
            if t['owner'] and t['revision'] > t['acked_revision']:
                marks.append('spec changed')
            marks += [f['type'] for f in t['flags'] if not f['resolved']]
            extra = ('  [' + '; '.join(marks) + ']') if marks else ''
            print(f'  {t["id"]:<24} {areas.get(t["area"], "-"):<18} {who:<28} {ago(t["updated_at"]):<10} {t["title"]}{extra}')


def ready_tasks(state):
    return sorted(t['id'] for t in state['tasks'].values() if t['status'] == 'todo' and not unmet(state, t))


# ---------------------------------------------------------------------------------------------------
# Commands with side effects beyond workflow-state
# ---------------------------------------------------------------------------------------------------

def branch_tip(url, branch):
    result = git('ls-remote', '--exit-code', url, 'refs/heads/' + branch, check=False)
    return result.stdout.split()[0] if result.returncode == 0 and result.stdout.split() else None


def verify_publication(task, url):
    tip = branch_tip(url, task['branch'])
    if not task.get('published_sha') or tip != task['published_sha']:
        raise Failure('the task branch differs from its recorded checkpoint; publish again', 'publication')
    return tip


def is_merged(url, base, sha):
    with tempfile.TemporaryDirectory(prefix='workflow-verify-') as directory:
        git('init', '-q', directory)
        git('fetch', '-q', url, 'refs/heads/' + base, cwd=directory)
        head = git('rev-parse', 'FETCH_HEAD', cwd=directory).stdout.strip()
        if git('cat-file', '-e', sha + '^{commit}', cwd=directory, check=False).returncode:
            return False
        return git('merge-base', '--is-ancestor', sha, head, cwd=directory, check=False).returncode == 0


def merged_commit(url, base, task, repo=None, landed=None):
    """The commit that brought this task into base: the checkpoint itself (merge commit or fast-forward),
    a squash commit made here, or the merge commit GitHub recorded for a squash/rebase merged PR."""
    sha = task['published_sha']
    if is_merged(url, base, sha):
        return sha
    for candidate in (landed, pr_merge_commit(repo, task['branch']) if repo else None):
        if candidate and is_merged(url, base, candidate):
            return candidate
    return None


def cmd_publish(args):
    state = transaction()
    tid, task = get_task(state, {'task': args.task})
    require_owner(task, human(), {'session': args.session})
    if task['status'] != 'in_progress':
        raise Failure('claim the task before publishing', 'state')
    branch = git('symbolic-ref', '--short', 'HEAD').stdout.strip()
    if branch != task['branch']:
        raise Failure(f'publish from the task branch {task["branch"]} (current: {branch})')
    if git('status', '--porcelain', '--untracked-files=no').stdout.strip():
        raise Failure('commit your work first; publish never stages or commits files')
    sha = git('rev-parse', 'HEAD').stdout.strip()
    url = target_url()
    check_work_rules(state, task, args.session)
    pr = None
    try:
        if mode() == 'team':
            git('push', '-q', url, 'HEAD:refs/heads/' + branch)
            if branch_tip(url, branch) != sha:
                raise Failure('remote publication could not be verified', 'publication')
            repo = github_repo(url)
            if repo and not args.no_pr:
                pr = ensure_pr(repo, branch, state['settings']['base'], task, state)
    except Failure as exc:
        try:
            commit_op({'op': 'publish_failed', 'task': tid, 'session': args.session, 'message': str(exc)[:500]})
        except Failure:
            print('note: the failure could not be recorded; shared state may be stale', file=sys.stderr)
        raise
    record, task, _ = commit_op({'op': 'publish', 'task': tid, 'session': args.session, 'sha': sha, 'pr': pr})
    print(f'published {tid} at {sha}' + (f'\nPR: {pr["url"]}' if pr else ''))
    spec_notice(task, args.session)


def work_values(state):
    """Commit subjects and changed paths on HEAD since it left the base branch."""
    base = state['settings']['base']
    start = None
    for ref in (f'refs/remotes/{config("remote", "origin")}/{base}', 'refs/heads/' + base):
        if git('rev-parse', '--verify', '-q', ref, check=False).returncode == 0:
            start = git('merge-base', ref, 'HEAD', check=False).stdout.strip() or None
            if start:
                break
    if not start:
        return None
    subjects = git('log', '--no-merges', '--format=%s', f'{start}..HEAD').stdout.splitlines()
    paths = git('diff', '--name-only', start, 'HEAD').stdout.splitlines()
    return {'commit': [s for s in subjects if s.strip()], 'paths': [p for p in paths if p.strip()]}


def check_work_rules(state, task, session):
    """Commit and path rules: refuse on a blocking rule, otherwise record (or clear) flags."""
    if not any(r['target'] in ('commit', 'paths') for r in state['settings']['rules']):
        return
    values = work_values(state)
    if values is None:
        print(f'note: cannot find {state["settings"]["base"]} to check commit and path rules', file=sys.stderr)
        return
    broken = work_violations(state, task, values)
    blocking = [violation_text(r, bad) for r, bad in broken if r['severity'] == 'block']
    if blocking:
        raise Failure('repo rules refuse this publication:\n  ' + '\n  '.join(blocking) +
                      '\nFix it (for example: git commit --amend, or rebase to reword commits), then publish again.', 'rule')
    commit_op({'op': 'rule_check', 'task': task['id'], 'session': session, 'values': values})
    for rule, bad in broken:
        print('RULE: ' + violation_text(rule, bad))


def ensure_pr(repo, branch, base, task, state):
    found = run('gh', 'pr', 'list', '--repo', repo, '--head', branch, '--base', base, '--state', 'open',
                '--json', 'number,url', show_error=True)
    prs = json.loads(found.stdout or '[]')
    if prs:
        return {'number': prs[0]['number'], 'url': prs[0]['url']}
    body = (task['description'] or '').strip()
    if task['acceptance']:
        body += '\n\n## Acceptance criteria\n' + '\n'.join('- [ ] ' + a for a in task['acceptance'])
    body += f'\n\nTask `{task["id"]}` (agent workflow kit). Activity is recorded on the `{STATE_BRANCH}` branch.'
    title = render(state['settings']['pr_title_template'], task)[:256]
    created = run('gh', 'pr', 'create', '--repo', repo, '--draft', '--base', base, '--head', branch,
                  '--title', title, '--body', body.strip(), show_error=True)
    url = created.stdout.strip().splitlines()[-1]
    number = int(url.rstrip('/').split('/')[-1]) if url.rstrip('/').split('/')[-1].isdigit() else None
    return {'number': number, 'url': url}


def check_summary(rollup, required=()):
    """Failed and pending checks. Required checks that have not reported yet count as pending."""
    failed, pending = [], []
    seen = set()
    for check in rollup or []:
        name = check.get('name') or check.get('context') or 'check'
        seen.add(name)
        if check.get('__typename') == 'StatusContext' or ('state' in check and 'conclusion' not in check):
            state = (check.get('state') or '').upper()
            if state == 'SUCCESS':
                continue
            (pending if state in ('PENDING', 'EXPECTED', '') else failed).append(name)
        elif (check.get('status') or '').upper() != 'COMPLETED':
            pending.append(name)
        elif (check.get('conclusion') or '').upper() not in ('SUCCESS', 'NEUTRAL', 'SKIPPED'):
            failed.append(name)
    pending += [f'{name} (not reported yet)' for name in required if name not in seen]
    return failed, pending


class MergeRefused(Failure):
    def __init__(self, message, flag=None, paths=None):
        super().__init__(message, 'merge')
        self.flag = flag
        self.paths = paths or []


def github_merge(repo, task, settings):
    policy = settings['merge_policy']
    required = settings.get('required_checks') or []
    found = run('gh', 'pr', 'list', '--repo', repo, '--head', task['branch'], '--state', 'open',
                '--json', 'number', show_error=True)
    prs = json.loads(found.stdout or '[]')
    if not prs:
        raise Failure('no open pull request for this branch; publish first (without --no-pr)', 'merge')
    number = str(prs[0]['number'])
    for attempt in range(6):
        view = json.loads(run('gh', 'pr', 'view', number, '--repo', repo, '--json',
                              'mergeable,isDraft,headRefOid,statusCheckRollup,url', show_error=True).stdout)
        if view['mergeable'] != 'UNKNOWN':
            break
        time.sleep(2)
    if view['headRefOid'] != task['published_sha']:
        raise Failure('the pull request head is not the published checkpoint; publish again', 'publication')
    if view['mergeable'] == 'CONFLICTING':
        raise MergeRefused('the pull request has merge conflicts with the base branch', 'merge_conflict')
    if view['mergeable'] != 'MERGEABLE':
        raise Failure('GitHub has not computed mergeability yet; retry in a minute', 'retry')
    if policy in ('checks', 'approval') or required:
        # Required checks apply under every policy: naming them is a deliberate choice. Under auto,
        # only those checks matter; under checks/approval every reported check does.
        rollup = view.get('statusCheckRollup') or []
        if policy == 'auto':
            rollup = [c for c in rollup if (c.get('name') or c.get('context')) in required]
        failed, pending = check_summary(rollup, required)
        if failed:
            raise MergeRefused('checks failed: ' + ', '.join(failed), 'checks_failed')
        if pending:
            raise Failure('checks still running: ' + ', '.join(pending) + '; retry when they finish', 'retry')
    if view['isDraft']:
        run('gh', 'pr', 'ready', number, '--repo', repo, show_error=True)
    method = settings.get('merge_method') or 'merge'
    command = ['gh', 'pr', 'merge', number, '--repo', repo, '--' + method, '--match-head-commit', task['published_sha']]
    if method == 'squash':
        command += ['--subject', render(settings['pr_title_template'], task)[:256] + f' (#{number})']
    run(*command, show_error=True)
    return view['url']


def pr_merge_commit(repo, branch):
    """For squash/rebase merges: the merge commit of this branch's merged pull request, if any."""
    if not repo or not have('gh'):
        return None
    found = run('gh', 'pr', 'list', '--repo', repo, '--head', branch, '--state', 'merged',
                '--json', 'number,mergeCommit', check=False)
    if found.returncode:
        return None
    prs = json.loads(found.stdout or '[]')
    return ((prs[0].get('mergeCommit') or {}).get('oid') if prs else None) or None


def checked_out_worktree(branch):
    current = None
    for line in git('worktree', 'list', '--porcelain').stdout.splitlines():
        if line.startswith('worktree '):
            current = line[len('worktree '):]
        elif line == 'branch refs/heads/' + branch:
            return current
    return None


def git_merge(task, settings, url, local):
    base = settings['base']
    sha = task['published_sha']
    for attempt in range(4):
        with tempfile.TemporaryDirectory(prefix='workflow-merge-') as directory:
            git('init', '-q', directory)
            git('config', 'user.name', human(), cwd=directory)
            git('config', 'user.email', git('config', '--get', 'user.email', check=False).stdout.strip() or 'workflow@localhost', cwd=directory)
            git('fetch', '-q', url, f'refs/heads/{base}:refs/remotes/o/base', f'refs/heads/{task["branch"]}:refs/remotes/o/task', cwd=directory)
            git('checkout', '-q', '-B', 'work', 'refs/remotes/o/base', cwd=directory)
            if git('merge-base', '--is-ancestor', sha, 'HEAD', cwd=directory, check=False).returncode == 0:
                return git('rev-parse', 'HEAD', cwd=directory).stdout.strip()
            squash = settings.get('merge_method') == 'squash'
            if squash:
                merged = git('merge', '--squash', '-q', sha, cwd=directory, check=False)
            else:
                # Local mode has no rebase: rebase falls back to a merge commit (noted by cmd_merge).
                merged = git('merge', '--no-ff', '-q', '-m', f'Merge {task["branch"]}: {task["title"]}', sha, cwd=directory, check=False)
            if merged.returncode:
                paths = git('diff', '--name-only', '--diff-filter=U', cwd=directory, check=False).stdout.split()
                raise MergeRefused('merge conflicts with ' + base + ': ' + (', '.join(paths) or 'see git output'),
                                   'merge_conflict', paths)
            if squash:
                if git('diff', '--cached', '--quiet', cwd=directory, check=False).returncode == 0:
                    return git('rev-parse', 'HEAD', cwd=directory).stdout.strip()  # already squashed in
                git('commit', '-q', '-m', render(settings['pr_title_template'], task)[:256],
                    '-m', f'Squashed from {task["branch"]} at {sha} (task {task["id"]}).', cwd=directory)
            if settings['merge_policy'] in ('checks', 'approval') and settings.get('check_command'):
                checks = subprocess.run(settings['check_command'], shell=True, cwd=directory, text=True, capture_output=True)
                if checks.returncode:
                    tail = ' '.join((checks.stdout + checks.stderr).split())[-400:]
                    raise MergeRefused(f'check command failed ({settings["check_command"]}): {tail}', 'checks_failed')
            result = git('rev-parse', 'HEAD', cwd=directory).stdout.strip()
            worktree = checked_out_worktree(base) if local else None
            if worktree:
                temp_ref = 'refs/workflow/merge/' + task['id']
                git('push', '-q', '-f', url, f'HEAD:{temp_ref}', cwd=directory)
                try:
                    forward = git('merge', '--ff-only', '-q', result, cwd=worktree, check=False)
                finally:
                    git('update-ref', '-d', temp_ref, check=False)
                if forward.returncode == 0:
                    return result
                if git('rev-parse', 'HEAD', cwd=worktree).stdout.strip() == git('rev-parse', 'refs/remotes/o/base', cwd=directory).stdout.strip():
                    raise Failure(f'{base} is checked out at {worktree} with local changes that block the merge; commit or stash them', 'merge')
            elif git('push', '-q', url, 'HEAD:refs/heads/' + base, cwd=directory, check=False).returncode == 0:
                return result
        time.sleep(0.2 * (attempt + 1))
    raise Failure(f'{base} kept moving during the merge; run merge again', 'retry')


def cmd_merge(args):
    state = transaction()
    tid, task = get_task(state, {'task': args.task})
    actor = human()
    session = identifier(args.session, 'session')
    if task['status'] == 'in_progress':
        require_owner(task, actor, {'session': session})
    elif task['status'] != 'review':
        raise Failure(f'task is {task["status"]}; only in-progress or review tasks can be merged', 'state')
    url = target_url()
    verify_publication(task, url)
    settings = state['settings']
    policy = settings['merge_policy']
    if policy == 'approval' and task['approved_sha'] != task['published_sha']:
        raise Failure('this project requires approval of the published checkpoint before merging '
                      f'(someone runs: workflow.py approve {tid}, or approves it on the dashboard)', 'approval')
    repo = github_repo(url) if mode() == 'team' else None
    landed = None
    try:
        if repo and not args.no_pr:
            where = github_merge(repo, task, settings)
        else:
            if settings.get('merge_method') == 'rebase':
                print('note: rebase merges need GitHub; merging with a merge commit instead', file=sys.stderr)
            if settings.get('required_checks') and not settings.get('check_command'):
                print('note: required checks are GitHub checks; without a pull request only check_command runs', file=sys.stderr)
            where = git_merge(task, settings, url, mode() != 'team')
            if settings.get('merge_method') == 'squash':
                landed = where
    except MergeRefused as exc:
        if exc.flag:
            commit_op({'op': 'flag', 'task': tid, 'session': session,
                       'flag': {'type': exc.flag, 'message': str(exc), 'paths': exc.paths}})
        raise
    for attempt in range(5):
        merged_sha = merged_commit(url, settings['base'], task, repo if not args.no_pr else None, landed)
        if merged_sha:
            break
        time.sleep(1)
    else:
        raise Failure('merge reported success but the checkpoint is not in the base branch yet; run set-status later', 'retry')
    record, _, _ = commit_op({'op': 'done', 'task': tid, 'session': session, 'sha': merged_sha})
    print(f'merged {tid} into {settings["base"]}' + (f' ({where})' if where and where.startswith('http') else ''))
    unlocked = (record or {}).get('details', {}).get('unlocked') or []
    if unlocked:
        print('now ready: ' + ', '.join(unlocked))


def cmd_set_status(args):
    state = transaction()
    tid, task = get_task(state, {'task': args.task})
    url = target_url()
    verify_publication(task, url)
    repo = github_repo(url) if mode() == 'team' else None
    merged_sha = merged_commit(url, state['settings']['base'], task, repo)
    if not merged_sha:
        raise Failure('the published checkpoint is not in the base branch'
                      + ('' if repo else ' (squash/rebase merges are detected through GitHub pull requests only)'), 'state')
    record, _, _ = commit_op({'op': 'done', 'task': tid, 'sha': merged_sha})
    print(f'{tid} marked done')
    unlocked = (record or {}).get('details', {}).get('unlocked') or []
    if unlocked:
        print('now ready: ' + ', '.join(unlocked))


def cmd_init(args):
    previous = mode()
    team = bool(args.team) or (previous == 'team' and not getattr(args, 'local', False))
    if team:
        git('remote', 'get-url', args.remote)
        set_config('remote', args.remote)
    if args.human:
        set_config('human', identifier(args.human, 'human'))
    set_config('mode', 'team' if team else 'local')
    if not config('human'):
        set_config('human', guess_human())
    url = target_url(team)
    if team and previous != 'team':
        local_state = branch_tip(target_url(False), STATE_BRANCH)
        remote_state = branch_tip(url, STATE_BRANCH)
        if local_state and not remote_state:
            git('push', '-q', url, f'{local_state}:refs/heads/{STATE_BRANCH}')
            print('published local coordination to the team remote')
        elif local_state and remote_state and local_state != remote_state:
            print('note: the team remote already has coordination; it is now authoritative (local history kept)')
    seeds = read_task_files()
    actor = human()

    def initialize(state):
        created = state is None
        if created:
            state = new_state(args.base)
        added = []
        at = now()
        for tid, seed in seeds.items():
            if tid in state['tasks']:
                continue
            task = blank_task(tid, at)
            fields = seed_to_op(seed, state)
            deps = fields.pop('depends_on', [])
            try:
                task.update(clean_fields(state, tid, fields))
                if 'branch' not in fields:
                    task['branch'] = template_branch(state, task)
            except Failure as exc:
                print(f'note: {tid}: {exc}', file=sys.stderr)
                continue
            task['depends_on'] = deps
            task['file_sha'] = spec_hash(seed)
            state['tasks'][tid] = task
            added.append(tid)
        for tid in added:
            missing = [d for d in state['tasks'][tid]['depends_on'] if d not in state['tasks']]
            if missing:
                print(f'note: {tid}: dropped unknown dependencies {missing}', file=sys.stderr)
                state['tasks'][tid]['depends_on'] = [d for d in state['tasks'][tid]['depends_on'] if d in state['tasks']]
        check_graph(state)
        refresh_overlaps(state, at)
        refresh_rule_flags(state, at)
        if not created and not added:
            return None, (state, [])
        record = {'id': str(uuid.uuid4()), 'at': at, 'human': actor, 'origin': 'cli',
                  'type': 'INITIALIZED' if created else 'REGISTERED', 'task': None, 'session': None,
                  'message': None, 'details': {'tasks': added}, '_state': state}
        return record, (state, added)

    state, added = transaction(initialize, allow_create=True, url=url)
    where = 'team remote ' + config('remote', 'origin') if team else 'this repository (local mode)'
    print(f'coordination ready on {STATE_BRANCH} in {where}; you are "{actor}"')
    if added:
        print('registered tasks: ' + ', '.join(added))
    print(f'{len(state["tasks"])} task(s). Next: python3 scripts/workflow.py board')


def cmd_migrate(args):
    seeds = read_task_files()
    actor = human()
    base = config('base', 'main')

    def convert(old):
        if old.get('version') == SCHEMA_VERSION:
            return None, 'already on schema v2'
        at = now()
        state = migrate_v1(old, base, seeds, at)
        record = {'id': str(uuid.uuid4()), 'at': at, 'human': actor, 'origin': 'cli', 'type': 'MIGRATED',
                  'task': None, 'session': None, 'message': 'schema v1 -> v2',
                  'details': {'tasks': sorted(state['tasks'])}, '_state': state}
        return record, f'migrated {len(state["tasks"])} task(s) to schema v2'

    print(transaction(convert, accept_versions=(1, SCHEMA_VERSION)))


# ---------------------------------------------------------------------------------------------------
# Machine interface used by the AyeEye dashboard when it runs on your machine
# ---------------------------------------------------------------------------------------------------

UI_OPS = ('create', 'edit', 'confirm_spec', 'cancel', 'reopen', 'block', 'unblock', 'split', 'assign', 'unassign', 'approve', 'done',
          'resolve_flag', 'settings', 'area_set', 'area_remove', 'rule_set', 'rule_remove', 'deploy_lock', 'deploy_unlock')


def read_blobs(cwd, specs):
    """Read many blobs with one `git cat-file --batch` call. Returns {spec: bytes}."""
    if not specs:
        return {}
    proc = subprocess.run(['git', 'cat-file', '--batch'], cwd=cwd, input=('\n'.join(specs) + '\n').encode(),
                          capture_output=True)
    out, pos, result = proc.stdout, 0, {}
    for spec in specs:
        end = out.index(b'\n', pos)
        header = out[pos:end].decode().split()
        pos = end + 1
        if len(header) < 3 or header[1] != 'blob':
            continue
        size = int(header[2])
        result[spec] = out[pos:pos + size]
        pos += size + 1
    return result


def snapshot_at(cwd, rev, limit):
    blobs = read_blobs(cwd, [rev + ':state.json'])
    if rev + ':state.json' not in blobs:
        raise Failure('workflow-state exists but has no state.json')
    state = normalize_settings(json.loads(blobs[rev + ':state.json']))
    names = git('ls-tree', '--name-only', rev, 'events/', cwd=cwd).stdout.split()
    names = sorted(names)[-limit:] if limit else []
    events = []
    for spec, data in read_blobs(cwd, [rev + ':' + n for n in names]).items():
        try:
            events.append(json.loads(data))
        except ValueError:
            continue
    events.sort(key=lambda e: e.get('at') or '', reverse=True)
    return state, events


BACKLOG_FILE = 'docs/delivery/backlog.md'
BACKLOG_STATUS_ORDER = ('blocked', 'in_progress', 'review', 'todo', 'done', 'cancelled')


def render_backlog(state, name=None):
    """The board as a read-only Markdown backlog (for handoffs and readers without the dashboard).

    Generated, never edited: the board is the one list people change. Deterministic (no timestamps), so
    regenerating an unchanged board produces the same bytes and a stale copy shows up as a diff.
    """
    tasks = sorted(state['tasks'].values(), key=lambda t: (BACKLOG_STATUS_ORDER.index(t['status']), t['id']))
    areas = {a['id']: a['label'] for a in state['settings']['areas']}

    def cell(value):
        return ' '.join(str(value or '').split()).replace('|', '\\|') or '—'

    lines = [f'# Backlog{": " + name if name else ""}', '',
             '<!-- GENERATED by `python3 scripts/workflow.py backlog export` from the AyeEye board. Do not edit by hand:',
             '     change tasks on the board (dashboard or CLI) and regenerate. -->', '',
             '> Read-only copy of the board. The board is the working list.', '',
             '| Task | Title | Area | Status | Assignee | Depends on | Blocked because |',
             '| --- | --- | --- | --- | --- | --- | --- |']
    for t in tasks:
        reason = ''
        if t['status'] == 'blocked':
            reason = t.get('blocked_reason') or ''
        lines.append('| ' + ' | '.join([f'`{t["id"]}`', cell(t['title']), cell(areas.get(t['area'], t['area'])), t['status'],
                                       cell(t['assignee']), cell(', '.join(t['depends_on'])), cell(reason)]) + ' |')
    if not tasks:
        lines.append('| — | (no tasks yet) | | | | | |')
    return '\n'.join(lines) + '\n'


DEPLOY_LOG_FILE = 'docs/delivery/deploy-log.md'


def render_deploy_log(state, name=None):
    """The board's deploy records as a read-only Markdown log, oldest first, so new deploys append.

    Generated, never edited (same pattern as the backlog). Deterministic: an unchanged board gives the same bytes.
    """
    sf = state['settings'].get('salesforce') or default_salesforce()

    def cell(value):
        return ' '.join(str(value or '').split()).replace('|', '\\|') or '—'

    lines = [f'# Deploy log{": " + name if name else ""}', '',
             '<!-- GENERATED by `python3 scripts/workflow.py sf log` from the deploy records on the board. Do not edit by hand:',
             '     `workflow.py sf deploy` and `sf retrieve` record every run. -->', '',
             '> Read-only copy of the deploys made through `workflow.py sf`. Deploys made with plain `sf`, VS Code or',
             '> change sets are not recorded, so this is not the full history of the org.', '',
             f'Modes: `official` (from the base branch, clean and up to date) · `dev` (from a task branch: merge or revert it '
             f'within {sf["dev_deploy_hours"]} hours).', '',
             '| ID | Date (UTC) | Who | Kind | Mode | Task | Branch @ commit | Org | Scope | Tests | Result |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for d in state.get('deploys') or []:
        where = (f'`{d["branch"]}`' if d['branch'] else '—') + (f' @ `{d["sha"][:7]}`' if d['sha'] else '')
        lines.append('| ' + ' | '.join([d['id'], d['at'][:16].replace('T', ' '), cell(d['human']), d['kind'], d['mode'] or '—',
                                       f'`{d["task"]}`' if d['task'] else '—', where, f'`{d["org"]}`',
                                       cell(', '.join(d['scope'])), cell(', '.join(d['tests'])),
                                       ('✅ ok' if d['result'] == 'ok' else '❌ failed')]) + ' |')
    if not state.get('deploys'):
        lines.append('| — | (no deploys yet) | | | | | | | | | |')
    return '\n'.join(lines) + '\n'


def write_generated(path, text, check, stdout, what, hint):
    if stdout:
        sys.stdout.write(text)
        return
    target = root() / path
    current = target.read_text() if target.exists() else None
    if check:
        if current != text:
            raise Failure(f'{path} is out of date with the board; run: {hint}', 'state')
        print(f'{path} matches the board')
        return
    if current == text:
        print(f'{path} already matches the board')
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    print(f'wrote {path} from the board ({what}); commit it in your next PR')


def cmd_backlog_export(args):
    state = transaction()
    write_generated(BACKLOG_FILE, render_backlog(state, args.name), args.check, args.stdout,
                    f'{len(state["tasks"])} task(s)', 'workflow.py backlog export')


# --- workflow.py sf: Salesforce CLI wrappers (explicit scope, deploy lock, deploy records) --------------

def sf_scope(args):
    scope = [f'source-dir {v}' for v in args.source_dir or []] + [f'metadata {v}' for v in args.metadata or []] + \
            [f'manifest {v}' for v in args.manifest or []]
    return clean_scope(scope)


def sf_scope_args(scope):
    out = []
    for item in scope:
        kind, value = item.split(' ', 1)
        out += ['--' + kind, value]
    return out


def sf_test_args(tests, level):
    if tests:
        return ['--test-level', 'RunSpecifiedTests'] + [x for t in tests for x in ('--tests', t)]
    return ['--test-level', level] if level else []


def current_branch():
    return git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()


def branch_task(state, branch):
    return next((t for t in state['tasks'].values() if t['branch'] == branch and t['status'] not in CLOSED), None)


def sf_target(state, args, task):
    """Resolve the org for a command: --org, else the task's org, else default_org. Refuses placeholders."""
    sf = require_salesforce(state)
    alias = args.org or (task_org(state, task) if task else None) or sf['default_org']
    if alias is None:
        raise Failure('no org: pass --org, or set default_org (workflow.py sf config default_org=<alias>)', 'state')
    if is_placeholder(alias):
        raise Failure(f'org {alias} is still a placeholder; set the real alias first (see the open question about the org)', 'state')
    return known_org(sf, alias)


def run_sf(argv):
    """Run the Salesforce CLI with its output on this terminal. Returns True on success."""
    if not have('sf'):
        raise Failure('Salesforce CLI (sf) not found; install it: https://developer.salesforce.com/tools/salesforcecli')
    print('$ ' + ' '.join(argv), flush=True)
    return subprocess.run(argv).returncode == 0


def confirm(prompt, expected, assume_yes):
    if assume_yes:
        return
    if not sys.stdin.isatty():
        raise Failure(f'{prompt}: confirmation needed; run in a terminal or pass --yes')
    if input(f'{prompt} [type {expected!r} to continue]: ').strip() != expected:
        raise Failure('aborted; nothing was deployed')


def dirty():
    return bool(git('status', '--porcelain').stdout.strip())


def sf_task(state, args):
    if getattr(args, 'task', None):
        return get_task(state, {'task': args.task})[1]
    return branch_task(state, current_branch())


def cmd_sf_validate(args):
    state = transaction()
    org = sf_target(state, args, sf_task(state, args))
    scope = sf_scope(args)
    ok = run_sf(['sf', 'project', 'deploy', 'validate', *sf_scope_args(scope), '--target-org', org, '--wait', str(args.wait),
                 *sf_test_args(args.tests, args.test_level or 'RunLocalTests')])
    if not ok:
        raise Failure('validation failed (nothing was saved in the org)', 'state')
    print(f'validation OK against {org}')


def official_checks(state):
    base = state['settings']['base']
    branch = current_branch()
    if branch != base:
        raise Failure(f'an official deploy runs only from {base}; you are on {branch}. Use --dev to test a task branch')
    remote = config('remote', 'origin')
    if git('remote', 'get-url', remote, check=False).returncode == 0:
        git('fetch', '-q', remote, base)
        behind = int(git('rev-list', '--count', f'HEAD..{remote}/{base}').stdout.strip())
        ahead = int(git('rev-list', '--count', f'{remote}/{base}..HEAD').stdout.strip())
        if behind:
            raise Failure(f'{base} is {behind} commit(s) behind {remote}/{base}; pull first', 'state')
        if ahead:
            raise Failure(f'{base} has {ahead} local commit(s) not on {remote}/{base}; nothing reaches {base} without a PR', 'state')
    return branch


def cmd_sf_deploy(args):
    state = transaction()
    sf = require_salesforce(state)
    scope = sf_scope(args)
    if dirty():
        raise Failure('you have uncommitted changes; commit or stash them first (a deploy must match a commit)', 'state')
    mode = 'dev' if args.dev else 'official'
    task = sf_task(state, args)
    if mode == 'official':
        branch = official_checks(state)
    else:
        branch = current_branch()
        if branch == state['settings']['base']:
            raise Failure(f'--dev is for task branches; on {branch} run the official deploy', 'state')
        if task is None:
            raise Failure(f'no open task uses branch {branch}; pass --task <id> (a dev deploy must be merged or reverted)', 'not_found')
        print(f'warning: DEV deploy of {branch} (not merged). Deploy only what {task["id"]} owns; merge or revert within '
              f'{sf["dev_deploy_hours"]} hours.', file=sys.stderr)
    org = sf_target(state, args, task)
    sha = git('rev-parse', 'HEAD').stdout.strip()
    tid = task['id'] if task else None
    session = args.session or (task['owner']['session'] if task and task['owner'] and task['owner']['human'] == human() else None)
    # Lock first, so nobody deploys to the org between our validation and our deploy.
    locked = False
    if sf['deploy_lock'] != 'off':
        commit_op({'op': 'deploy_lock', 'org': org, 'task': tid, 'session': session, 'scope': scope,
                   'reason': f'{mode} deploy', 'take_over': args.take_over})
        locked = True
        print(f'deploy lock on {org} taken (shown on the board)')
    else:
        print(f'note: deploy_lock=off; nobody else sees that you are deploying to {org}', file=sys.stderr)
    print('note: the lock only works between people deploying through workflow.py sf; plain sf, VS Code and change sets ignore it',
          file=sys.stderr)
    ok = False
    try:
        if not args.skip_validate:
            if not run_sf(['sf', 'project', 'deploy', 'validate', *sf_scope_args(scope), '--target-org', org, '--wait',
                           str(args.wait), *sf_test_args(args.tests, args.test_level or 'RunLocalTests')]):
                raise Failure('check-only validation failed; nothing was deployed', 'state')
        confirm(f'{mode} deploy of {", ".join(scope)} to {org}', 'deploy', args.yes)
        ok = run_sf(['sf', 'project', 'deploy', 'start', *sf_scope_args(scope), '--target-org', org, '--wait', str(args.wait),
                     *sf_test_args(args.tests, args.test_level)])
        commit_op({'op': 'deploy_record', 'kind': 'deploy', 'mode': mode, 'org': org, 'scope': scope, 'tests': args.tests or [],
                   'branch': branch, 'sha': sha, 'result': 'ok' if ok else 'failed', 'task': tid, 'session': session})
    finally:
        if locked:
            commit_op({'op': 'deploy_unlock', 'org': org, 'session': session})
            print(f'deploy lock on {org} released')
    print(f'recorded on the board; refresh {DEPLOY_LOG_FILE} with: python3 scripts/workflow.py sf log')
    if not ok:
        raise Failure(f'deploy to {org} failed (recorded); check the error and do not leave the org half-deployed', 'state')
    print(f'{mode} deploy to {org} OK')


def cmd_sf_retrieve(args):
    state = transaction()
    task = sf_task(state, args)
    org = sf_target(state, args, task)
    scope = sf_scope(args)
    if dirty():
        print('warning: you have uncommitted changes; the retrieve can overwrite files in the scope', file=sys.stderr)
        confirm('retrieve anyway', 'yes', args.yes)
    ok = run_sf(['sf', 'project', 'retrieve', 'start', *sf_scope_args(scope), '--target-org', org, '--ignore-conflicts'])
    commit_op({'op': 'deploy_record', 'kind': 'retrieve', 'org': org, 'scope': scope, 'branch': current_branch(),
               'sha': git('rev-parse', 'HEAD').stdout.strip(), 'result': 'ok' if ok else 'failed',
               'task': task['id'] if task else None, 'session': args.session})
    if not ok:
        raise Failure(f'retrieve from {org} failed (recorded)', 'state')
    print('retrieved; review with git diff and commit only what your task owns (org UI changes: commit them the same day)')


def show_sf_status(state):
    sf = state['settings'].get('salesforce')
    if not sf:
        print('no Salesforce settings (add an org: workflow.py sf org add <alias> --kind sandbox)')
        return
    print(f'deploy_lock={sf["deploy_lock"]}  dev_deploy_hours={sf["dev_deploy_hours"]}  prefix={sf["prefix"] or "-"}')
    for org in sf['orgs']:
        marks = [org['kind'], 'shared' if org['shared'] else 'not shared']
        if org['alias'] == sf['default_org']:
            marks.append('default')
        areas = sorted(a for a, alias in sf['area_orgs'].items() if alias == org['alias'])
        if areas:
            marks.append('areas: ' + ', '.join(areas))
        if is_placeholder(org['alias']):
            marks.append('PLACEHOLDER')
        lock = (state.get('deploy_locks') or {}).get(org['alias'])
        held = f'  LOCKED by {lock["human"]} {ago(lock["at"])}' + (f' ({lock["task"]})' if lock['task'] else '') if lock else ''
        print(f'  {org["alias"]:<28} {", ".join(marks)}{held}')
    stamp = now()
    for t in sorted(state['tasks'].values(), key=lambda t: t['id']):
        for f in t['flags']:
            if f['type'] == 'dev_deploy' and not f['resolved']:
                print(f'DEV DEPLOY NOT MERGED {t["id"]}: {f["message"]}' + ('  (OVERDUE)' if f.get('due', stamp) < stamp else ''))
    for d in (state.get('deploys') or [])[-10:]:
        print(f'  {d["id"]} {d["at"][:16]} {d["human"]:<16} {d["kind"]:<8} {d["mode"] or "-":<8} {d["org"]:<20} {d["result"]:<6} '
              + ', '.join(d['scope']))


def sf_config_values(state, pairs):
    sf = state['settings'].get('salesforce')
    values = {}
    for text in pairs:
        key, value = parse_setting(text) if '=' in text else (text, None)
        if key not in SALESFORCE_FIELDS or key == 'orgs':
            raise Failure('sf config keys: default_org, area_orgs=area:alias,..., prefix, deploy_lock=off|warn|block, dev_deploy_hours')
        if key == 'dev_deploy_hours':
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise Failure('dev_deploy_hours must be a number')
        elif key == 'area_orgs':
            pairs_ = split_list(value or '') or []
            if any(':' not in p for p in pairs_):
                raise Failure('area_orgs=area:alias,area:alias ("" for none)')
            value = dict(p.split(':', 1) for p in pairs_)
        elif value in ('', 'none', None) and key in ('default_org', 'prefix'):
            value = None
        values[key] = value
    if not values:
        raise Failure('nothing to change (see: workflow.py sf config --help)')
    return values


def cmd_sf(args):
    action = args.action
    if action == 'validate':
        return cmd_sf_validate(args)
    if action == 'deploy':
        return cmd_sf_deploy(args)
    if action == 'retrieve':
        return cmd_sf_retrieve(args)
    if action == 'log':
        state = transaction()
        return write_generated(DEPLOY_LOG_FILE, render_deploy_log(state, args.name), args.check, args.stdout,
                               f'{len(state.get("deploys") or [])} record(s)', 'workflow.py sf log')
    state = transaction()
    if action in (None, 'status'):
        return show_sf_status(state)
    sf = state['settings'].get('salesforce')
    if action == 'org':
        orgs = [dict(o) for o in (sf or default_salesforce())['orgs']]
        if args.org_action == 'add':
            check_alias(args.alias)
            orgs = [o for o in orgs if o['alias'] != args.alias]
            orgs.append({'alias': args.alias, 'kind': args.kind,
                         'shared': args.kind == 'sandbox' if args.shared is None else args.shared})
            values = {'orgs': orgs}
            if not (sf or {}).get('default_org') or args.default:
                values['default_org'] = args.alias
        else:
            if not sf or args.alias not in [o['alias'] for o in sf['orgs']]:
                raise Failure(f'unknown org: {args.alias}', 'not_found')
            values = {'orgs': [o for o in orgs if o['alias'] != args.alias],
                      'area_orgs': {a: o for a, o in sf['area_orgs'].items() if o != args.alias}}
            if sf['default_org'] == args.alias:
                values['default_org'] = None
        op = {'op': 'settings', 'values': {'salesforce': values}}
    elif action == 'config':
        if args.disable:
            op = {'op': 'settings', 'values': {'salesforce': None}}
        else:
            op = {'op': 'settings', 'values': {'salesforce': sf_config_values(state, args.values)}}
    elif action == 'lock':
        task = sf_task(state, args)
        op = {'op': 'deploy_lock', 'org': args.org or (task_org(state, task) if task else None),
              'task': task['id'] if task else None, 'session': args.session, 'reason': args.reason,
              'scope': [f'source-dir {v}' for v in args.source_dir or []] + [f'metadata {v}' for v in args.metadata or []],
              'take_over': args.take_over}
    elif action == 'unlock':
        op = {'op': 'deploy_unlock', 'org': args.org, 'force': args.force, 'reason': args.reason, 'session': args.session}
    else:
        raise Failure('unknown sf command')
    record, task, state = commit_op(op)
    report(args, record, task, state)
    if record and action in ('org', 'config'):
        show_sf_status(state)


def sf_parser(sub):
    sfp = sub.add_parser('sf', help='Salesforce orgs: validate, deploy and retrieve with an explicit scope, deploy lock, deploy log')
    sfs = sfp.add_subparsers(dest='action')
    sfs.add_parser('status', help='orgs, locks, unmerged dev deploys and recent deploys')
    for name in ('validate', 'deploy', 'retrieve', 'lock'):
        p = sfs.add_parser(name)
        p.add_argument('-d', '--source-dir', action='append', help='a path to deploy; repeat for more')
        p.add_argument('-m', '--metadata', action='append', help='Type:Name (e.g. ApexClass:PFX_Router); repeat for more')
        if name != 'lock':
            p.add_argument('-x', '--manifest', action='append', help='a package.xml')
        p.add_argument('--org', help='org alias (default: the task area\'s org, else default_org)')
        p.add_argument('--task', help='task id (default: the open task whose branch is checked out)')
        p.add_argument('--session', help='your agent session')
        if name in ('validate', 'deploy'):
            p.add_argument('-t', '--tests', action='append', help='Apex test class (RunSpecifiedTests); repeat for more')
            p.add_argument('--test-level', help='sf test level when no --tests (validate default: RunLocalTests)')
            p.add_argument('--wait', type=int, default=int(os.environ.get('SF_WAIT', '30')), help='minutes (default 30)')
        if name == 'deploy':
            p.add_argument('--dev', action='store_true', help='deploy a task branch before merge (merge or revert it the same day)')
            p.add_argument('--skip-validate', action='store_true', help='skip the check-only validation (it already ran)')
        if name in ('deploy', 'lock'):
            p.add_argument('--take-over', action='store_true', help="take another person's lock (recorded; refused when deploy_lock=block)")
        if name in ('deploy', 'retrieve'):
            p.add_argument('--yes', action='store_true', help='do not ask for confirmation')
        if name == 'lock':
            p.add_argument('--reason')
    unlock = sfs.add_parser('unlock')
    unlock.add_argument('--org')
    unlock.add_argument('--force', action='store_true', help="release another person's lock (recorded)")
    unlock.add_argument('--reason')
    unlock.add_argument('--session')
    org = sfs.add_parser('org', help='add or remove an org').add_subparsers(dest='org_action', required=True)
    add = org.add_parser('add')
    add.add_argument('alias')
    add.add_argument('--kind', choices=ORG_KINDS, default='sandbox')
    add.add_argument('--shared', dest='shared', action='store_true', default=None)
    add.add_argument('--not-shared', dest='shared', action='store_false')
    add.add_argument('--default', action='store_true', help='make it the default org (the first org is the default)')
    org.add_parser('remove').add_argument('alias')
    cfg = sfs.add_parser('config', help='default_org=, area_orgs=area:alias,..., prefix=, deploy_lock=off|warn|block, dev_deploy_hours=')
    cfg.add_argument('values', nargs='*')
    cfg.add_argument('--disable', action='store_true', help='remove the Salesforce settings from the board')
    log = sfs.add_parser('log', help=f'write {DEPLOY_LOG_FILE} from the deploy records (generated; never edit it by hand)')
    log.add_argument('--name', help='project name for the heading')
    log.add_argument('--stdout', action='store_true')
    log.add_argument('--check', action='store_true', help='exit non-zero when the file differs from the board')


def cmd_snapshot(args):
    info = {'mode': mode() or 'none', 'human': config('human') or None, 'initialized': False,
            'head': None, 'state': None, 'events': [], 'version': None,
            'github': github_repo(target_url(True)) if git('remote', 'get-url', config('remote', 'origin'), check=False).returncode == 0 else None}
    if not mode():
        print(json.dumps(info))
        return
    ref = 'refs/heads/' + STATE_BRANCH
    if mode() == 'team':
        url = target_url()
        with tempfile.TemporaryDirectory(prefix='workflow-read-') as directory:
            git('init', '-q', directory)
            found = git('ls-remote', '--exit-code', url, ref, cwd=directory, check=False)
            if found.returncode not in (0, 2):
                raise Failure('cannot reach the coordination repository', 'offline')
            if found.returncode == 0:
                git('fetch', '-q', '--depth=1', url, ref, cwd=directory)
                info['head'] = git('rev-parse', 'FETCH_HEAD', cwd=directory).stdout.strip()
                info['state'], info['events'] = snapshot_at(directory, info['head'], args.events)
    else:
        found = git('rev-parse', '--verify', '-q', ref, check=False)
        if found.returncode == 0:
            info['head'] = found.stdout.strip()
            info['state'], info['events'] = snapshot_at(str(root()), info['head'], args.events)
    if info['state'] is not None:
        info['initialized'] = True
        info['version'] = info['state'].get('version')
        if info['version'] != SCHEMA_VERSION:
            info['state'], info['events'] = None, []
    print(json.dumps(info))


def cmd_apply_json(args):
    op = json.loads(sys.stdin.read() or '{}')
    if not isinstance(op, dict) or op.get('op') not in UI_OPS:
        raise Failure('operation not available from the dashboard: ' + str(op.get('op') if isinstance(op, dict) else op))
    if op['op'] in ('approve', 'done'):
        state = transaction()
        tid, task = get_task(state, op)
        url = target_url()
        verify_publication(task, url)
        clean = {'op': op['op'], 'task': tid}
        if op['op'] == 'done':
            merged_sha = merged_commit(url, state['settings']['base'], task, github_repo(url) if mode() == 'team' else None)
            if not merged_sha:
                raise Failure('the published checkpoint is not in the base branch yet', 'state')
            clean['sha'] = merged_sha
        op = clean
    record, task, state = commit_op(op, origin='ui')
    print(json.dumps({'event': record, 'state': state}))


def ensure_initialized():
    """First command in a clone: join the team if the remote already coordinates, else start locally."""
    if mode():
        return
    remote = config('remote', 'origin')
    team = False
    if git('remote', 'get-url', remote, check=False).returncode == 0:
        url = git('remote', 'get-url', remote).stdout.strip()
        found = git('ls-remote', '--exit-code', url, 'refs/heads/' + STATE_BRANCH, check=False)
        if found.returncode not in (0, 2):
            raise Failure(f'cannot reach {remote} to check for team coordination; run init (or init --team) explicitly', 'offline')
        team = found.returncode == 0
    print('note: joining team coordination on ' + remote if team else
          'note: starting local coordination (run init --team later to share it)', file=sys.stderr)
    stdout = sys.stdout
    sys.stdout = sys.stderr  # keep machine-readable output (sync) clean
    try:
        cmd_init(argparse.Namespace(team=team, human=None, remote=remote, base='main'))
    finally:
        sys.stdout = stdout


def split_list(value):
    return [x.strip() for x in value.split(',') if x.strip()] if value is not None else None


def spec_args(parser):
    parser.add_argument('--title')
    parser.add_argument('--description')
    parser.add_argument('--area', help='area id (see: workflow.py settings)')
    parser.add_argument('--branch')
    parser.add_argument('--deps', help='comma-separated task ids ("" for none)')
    parser.add_argument('--owns', help='comma-separated paths/globs ("" for none)')
    parser.add_argument('--docs', help='comma-separated doc paths')
    parser.add_argument('--acceptance', action='append', help='one criterion; repeat the flag for more')


def spec_fields(args):
    fields = {}
    for key, attr in (('title', 'title'), ('description', 'description'), ('branch', 'branch')):
        if getattr(args, attr) is not None:
            fields[key] = getattr(args, attr)
    if args.area is not None:
        fields['area'] = args.area or None
    for key, attr in (('depends_on', 'deps'), ('owns', 'owns'), ('docs', 'docs')):
        if getattr(args, attr) is not None:
            fields[key] = split_list(getattr(args, attr))
    if args.acceptance is not None:
        fields['acceptance'] = args.acceptance
    return fields


def parse_setting(text):
    if '=' not in text:
        raise Failure('use key=value, for example merge_policy=auto')
    key, value = text.split('=', 1)
    if key == 'stale_minutes':
        try:
            return key, int(value)
        except ValueError:
            raise Failure('stale_minutes must be a number')
    if key == 'check_command' and value.lower() in ('', 'none'):
        return key, None
    if key == 'required_checks':
        return key, split_list(value)
    return key, value


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init', help='set up coordination (local by default, --team to share via the remote)')
    init.add_argument('--human', help='your name on the board (default: GitHub login or git email)')
    init.add_argument('--team', action='store_true', help='store coordination on the shared remote')
    init.add_argument('--local', action='store_true', help='switch this clone back to local coordination')
    init.add_argument('--remote', default='origin')
    init.add_argument('--base', default='main')
    sub.add_parser('migrate', help='upgrade kit v1 coordination to schema v2')
    sub.add_parser('sync', help='print the full coordination state as JSON')
    sub.add_parser('board', help='print the task board')
    sub.add_parser('ready', help='list tasks whose dependencies are done')
    ctx = sub.add_parser('context', help='print a task specification for an agent')
    ctx.add_argument('task')

    task = sub.add_parser('task', help='create and change tasks').add_subparsers(dest='action', required=True)
    add = task.add_parser('add')
    add.add_argument('id')
    add.add_argument('--assignee')
    spec_args(add)
    edit = task.add_parser('edit')
    edit.add_argument('id')
    edit.add_argument('--expected-revision', type=int)
    edit.add_argument('--draft', action='store_true', help='mark the spec as drafted by an agent, for a human to review')
    edit.add_argument('--session', help='your agent session (edits by the owning session are not reported to it)')
    spec_args(edit)
    adopt = task.add_parser('adopt', help='take the spec from coordination/tasks/<id>.md into the board')
    adopt.add_argument('id')
    adopt.add_argument('--session')
    adopt.add_argument('--keep-board', action='store_true', help='keep the board spec and stop flagging this file version')
    for name in ('cancel', 'reopen', 'block', 'unblock'):
        p = task.add_parser(name)
        p.add_argument('id')
        p.add_argument('--reason')
    split = task.add_parser('split', help='replace a task by parts: split ID new-a[:Title] new-b[:Title]')
    split.add_argument('id')
    split.add_argument('parts', nargs='+')

    assign = sub.add_parser('assign')
    assign.add_argument('task')
    assign.add_argument('human', nargs='?')
    sub.add_parser('unassign').add_argument('task')
    for command in ('claim', 'ack', 'log', 'publish', 'release', 'merge'):
        p = sub.add_parser(command)
        p.add_argument('task')
        p.add_argument('session')
        if command == 'claim':
            p.add_argument('--force', action='store_true', help='start even if dependencies are not done')
        if command == 'log':
            p.add_argument('event', choices=LOG_EVENTS)
            p.add_argument('message', nargs='+')
        if command == 'release':
            p.add_argument('status', choices=['review', 'blocked', 'todo'], default='review', nargs='?')
        if command in ('publish', 'merge'):
            p.add_argument('--no-pr', action='store_true', help='skip GitHub pull requests (plain Git)')
    sub.add_parser('approve').add_argument('task')
    check = sub.add_parser('check', help='print spec notices only; exit 3 if the spec needs attention')
    check.add_argument('task')
    check.add_argument('session')
    status = sub.add_parser('set-status', help='mark a task done after a manual merge')
    status.add_argument('task')
    status.add_argument('status', choices=['done'])
    flag = sub.add_parser('flag').add_subparsers(dest='action', required=True)
    resolve = flag.add_parser('resolve')
    resolve.add_argument('task')
    resolve.add_argument('flag')
    resolve.add_argument('--note')
    settings = sub.add_parser('settings', help='show or change settings: merge_policy=auto|checks|approval, base=, check_command=, '
                              'stale_minutes=, branch_template=, pr_title_template=, merge_method=merge|squash|rebase, required_checks=a,b')
    settings.add_argument('values', nargs='*')
    area = sub.add_parser('area').add_subparsers(dest='action', required=True)
    area_set = area.add_parser('set')
    area_set.add_argument('id')
    area_set.add_argument('--label')
    area_set.add_argument('--color')
    area.add_parser('remove').add_argument('id')
    rules = sub.add_parser('rules', help='repo rules: branch names, commit and PR title formats, merge method, checks')
    rules_sub = rules.add_subparsers(dest='action')
    for name in ('add', 'edit'):
        p = rules_sub.add_parser(name)
        p.add_argument('id')
        p.add_argument('--label')
        p.add_argument('--target', choices=RULE_TARGETS, help='what the rule checks')
        p.add_argument('--match', choices=['glob', 'regex'])
        p.add_argument('--pattern', action='append', help='a pattern; repeat for more (glob: a leading ! excludes)')
        p.add_argument('--forbid', action='store_true', help='values must NOT match (expect=no_match)')
        p.add_argument('--require', action='store_true', help='values must match (expect=match, the default)')
        p.add_argument('--severity', choices=['warn', 'block'])
        p.add_argument('--message', help='why the rule exists, shown with every violation')
        p.add_argument('--areas', help='comma-separated areas the rule applies to ("" for all)')
    rules_sub.add_parser('remove').add_argument('id')
    rcheck = rules_sub.add_parser('check', help='list open tasks (and this branch\'s commits) that break a rule')
    rcheck.add_argument('task', nargs='?')
    detect = rules_sub.add_parser('detect', help='propose rules from GitHub rulesets, branch protection and Actions')
    detect.add_argument('--apply', action='store_true', help='save the proposal to the board')
    detect.add_argument('--json', action='store_true')
    backlog = sub.add_parser('backlog', help='read-only Markdown copy of the board').add_subparsers(dest='action', required=True)
    exp = backlog.add_parser('export', help=f'write {BACKLOG_FILE} from the board (generated; never edit it by hand)')
    exp.add_argument('--name', help='project name for the heading')
    exp.add_argument('--stdout', action='store_true', help='print instead of writing the file')
    exp.add_argument('--check', action='store_true', help='exit non-zero when the file differs from the board')
    sf_parser(sub)
    snap = sub.add_parser('snapshot', help='JSON state plus recent events (for the dashboard)')
    snap.add_argument('--events', type=int, default=300)
    sub.add_parser('apply-json', help='apply one JSON operation from stdin (for the dashboard)')
    args = parser.parse_args()
    if args.command == 'snapshot':
        return cmd_snapshot(args)
    if args.command == 'apply-json':
        return cmd_apply_json(args)

    if args.command == 'init':
        return cmd_init(args)
    if args.command == 'migrate':
        return cmd_migrate(args)
    ensure_initialized()
    if args.command == 'sync':
        print(json.dumps(transaction(), indent=2, sort_keys=True))
    elif args.command == 'board':
        show_board(transaction())
    elif args.command == 'ready':
        print('\n'.join(ready_tasks(transaction())) or 'no task is ready')
    elif args.command == 'context':
        show_context(transaction(), args.task)
    elif args.command == 'check':
        cmd_check(args)
    elif args.command == 'task' and args.action == 'adopt':
        cmd_adopt(args)
    elif args.command == 'publish':
        cmd_publish(args)
    elif args.command == 'merge':
        cmd_merge(args)
    elif args.command == 'backlog':
        cmd_backlog_export(args)
    elif args.command == 'sf':
        cmd_sf(args)
    elif args.command == 'set-status':
        cmd_set_status(args)
    elif args.command == 'rules' and args.action in (None, 'check', 'detect'):
        if args.action is None:
            show_rules(transaction())
        elif args.action == 'check':
            cmd_rules_check(args)
        else:
            cmd_rules_detect(args)
    elif args.command == 'settings' and not args.values:
        state = transaction()
        s = state['settings']
        print(f'base={s["base"]}\nmerge_policy={s["merge_policy"]}\ncheck_command={s["check_command"] or ""}\nstale_minutes={s["stale_minutes"]}')
        print('areas: ' + ', '.join(f'{a["id"]} ({a["label"]}, {a["color"]})' for a in s['areas']))
        print(f'branch_template={s["branch_template"]}\npr_title_template={s["pr_title_template"]}\n'
              f'merge_method={s["merge_method"]}\nrequired_checks={",".join(s["required_checks"])}')
        print(f'rules: {len(s["rules"])} (see: workflow.py rules)')
        if s.get('salesforce'):
            print(f'salesforce: {len(s["salesforce"]["orgs"])} org(s), default {s["salesforce"]["default_org"] or "-"} (see: workflow.py sf)')
    else:
        op = build_op(args)
        record, task, state = commit_op(op)
        report(args, record, task, state)


def build_op(args):
    c = args.command
    if c == 'task':
        if args.action == 'add':
            return {'op': 'create', 'task': args.id, 'fields': spec_fields(args), 'assignee': args.assignee}
        if args.action == 'edit':
            return {'op': 'edit', 'task': args.id, 'fields': spec_fields(args), 'expected_revision': args.expected_revision,
                    'draft': args.draft, 'session': args.session}
        if args.action in ('cancel', 'reopen', 'block', 'unblock'):
            return {'op': args.action, 'task': args.id, 'reason': args.reason}
        parts = []
        for part in args.parts:
            pid, _, title = part.partition(':')
            parts.append({'id': pid, 'title': title or None})
        return {'op': 'split', 'task': args.id, 'parts': parts}
    if c == 'assign':
        return {'op': 'assign', 'task': args.task, 'human': args.human}
    if c == 'unassign':
        return {'op': 'unassign', 'task': args.task}
    if c == 'claim':
        return {'op': 'claim', 'task': args.task, 'session': args.session, 'force': args.force}
    if c == 'ack':
        return {'op': 'ack', 'task': args.task, 'session': args.session}
    if c == 'log':
        return {'op': 'log', 'task': args.task, 'session': args.session, 'event': args.event, 'message': ' '.join(args.message)}
    if c == 'release':
        if args.status == 'review':
            state = transaction()
            verify_publication(get_task(state, {'task': args.task})[1], target_url())
        return {'op': 'release', 'task': args.task, 'session': args.session, 'status': args.status}
    if c == 'approve':
        state = transaction()
        verify_publication(get_task(state, {'task': args.task})[1], target_url())
        return {'op': 'approve', 'task': args.task}
    if c == 'flag':
        return {'op': 'resolve_flag', 'task': args.task, 'flag': args.flag, 'note': args.note}
    if c == 'settings':
        return {'op': 'settings', 'values': dict(parse_setting(v) for v in args.values)}
    if c == 'rules':
        if args.action == 'remove':
            return {'op': 'rule_remove', 'rule': args.id}
        if args.forbid and args.require:
            raise Failure('use --forbid or --require, not both')
        rule = {'id': args.id}
        for key in ('label', 'target', 'match', 'severity', 'message'):
            if getattr(args, key) is not None:
                rule[key] = getattr(args, key)
        if args.pattern:
            rule['patterns'] = args.pattern
        if args.forbid or args.require:
            rule['expect'] = 'no_match' if args.forbid else 'match'
        if args.areas is not None:
            rule['areas'] = split_list(args.areas)
        state = transaction()
        exists = any(r['id'] == args.id for r in state['settings']['rules'])
        if args.action == 'edit' and not exists:
            raise Failure(f'unknown rule: {args.id} (add it with: workflow.py rules add {args.id} --target ... --pattern ...)', 'not_found')
        if args.action == 'add':
            if exists:
                raise Failure(f'rule {args.id} already exists; use rules edit', 'conflict')
            if not args.pattern:
                raise Failure('rules add needs --pattern')
            if args.match is None and rule.get('target') == 'commit':
                rule['match'] = 'regex'  # commit subjects are not paths: regex is the useful default
        return {'op': 'rule_set', 'rule': rule}
    if c == 'area':
        if args.action == 'set':
            return {'op': 'area_set', 'area': {'id': args.id, 'label': args.label, 'color': args.color}}
        return {'op': 'area_remove', 'area': args.id}
    raise Failure('unknown command')


def report(args, record, task, state):
    if record is None:
        print('no change')
        return
    label = record['type'].lower().replace('_', ' ')
    if record['type'] == 'RULE_CHANGED':
        label = 'rule added' if (record.get('details') or {}).get('created') else 'rule changed'
    print(f'{label}: {record["task"] or ""}'.rstrip(': ').strip())
    details = record.get('details') or {}
    if record['type'] == 'CLAIMED':
        print(f'branch: {task["branch"]}')
        if details.get('forced_dependencies'):
            print('warning: started before dependencies were done: ' + ', '.join(details['forced_dependencies']))
        base = state['settings']['base']
        start = f'origin/{base}' if mode() == 'team' else base
        print(f'next: git worktree add .worktrees/{task["id"]} -b {task["branch"]} {start}')
        print(f'      python3 scripts/workflow.py context {task["id"]}')
    if record['type'] == 'SPLIT':
        print('created: ' + ', '.join(details.get('into', [])))
    for tid, move in (details.get('rebranched') or {}).items():
        print(f'branch of {tid}: {move["from"]} -> {move["to"]} (follows the new template)')
    if record['type'] == 'RULE_CHANGED':
        rule = next(r for r in state['settings']['rules'] if r['id'] == details['rule'])
        print(describe_rule(rule))
    if record['type'] in ('RULE_CHANGED', 'RULE_REMOVED', 'SETTINGS_CHANGED'):
        flagged = sorted(t['id'] for t in state['tasks'].values()
                         if any(f['type'] == 'rule' and not f['resolved'] for f in t['flags']))
        if flagged:
            print('tasks breaking a rule: ' + ', '.join(flagged))
    if task:
        print_flags(task)
        spec_notice(task, getattr(args, 'session', None))
        if record['type'] == 'CLAIMED':
            underspec_notice(task, getattr(args, 'session', None))
        if record['type'] != 'FLAGGED':
            drift_notice(task)


if __name__ == '__main__':
    try:
        main()
    except (Failure, OSError, ValueError, KeyError) as exc:
        if len(sys.argv) > 1 and (sys.argv[1] in ('snapshot', 'apply-json') or '--json' in sys.argv):
            print(json.dumps({'error': getattr(exc, 'code', 'invalid'), 'message': str(exc)}))
        else:
            print('error: ' + str(exc), file=sys.stderr)
        sys.exit(1)
