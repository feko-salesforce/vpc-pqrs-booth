# Workflow (agent workflow kit v2)

One protocol for one person or a whole team. Tasks, assignments, agent activity, flags and settings live
on a `workflow-state` branch as `state.json` plus one immutable `events/*.json` record per change.

- **Local mode** (default): the branch lives only in this repository. No remote and no login needed.
- **Team mode** (`init --team`): the same branch lives on the shared remote, so every clone and the AyeEye
  dashboard see the same board. Switching is one command and keeps the whole history.

All commands are `python3 scripts/workflow.py <command>`; the `scripts/*.sh` files are short aliases.
Requirements: Git and Python 3.9+. Team mode on GitHub also uses `gh` (authenticated) for pull requests.

## Setup

```bash
python3 scripts/workflow.py init                 # local mode; name defaults to your git email
python3 scripts/workflow.py init --team          # share via origin (pushes existing local state)
python3 scripts/workflow.py init --human felipe  # set the name shown on the board
```

The first command in a fresh clone sets itself up: it joins team mode when the remote already has
`workflow-state`, otherwise it starts local mode. `coordination/tasks/*.md` files are optional seed input:
init registers any task file not yet on the board (title, area, acceptance, docs, branch, deps, owns).
After that the board is the source of truth; edit tasks with commands or the dashboard, not the files.

## Tasks change; that is expected

```bash
workflow.py task add login --title "Login page" --area web --deps api --owns "src/login/**" \
  --acceptance "Users can sign in" --acceptance "Errors are shown"
workflow.py task edit login --owns "src/login/**,src/shared/auth.ts"   # allowed at any time
workflow.py task split login login-ui:"Login UI" login-api:"Login API" # dependents rewired to the parts
workflow.py task cancel login --reason "moved to SSO"                  # cancelled tasks stop blocking
workflow.py task reopen login                                          # done/cancelled -> todo
workflow.py task block login --reason "waits on OQ-01"                # park a to-do task on an outside answer
workflow.py task unblock login                                         # blocked -> todo (it can also just be claimed)
workflow.py backlog export [--check]                                   # read-only docs/delivery/backlog.md from the board
workflow.py assign login [human] / unassign login                      # planning, not starting work
workflow.py board | ready | context <task> | sync
```

Every change is recorded as an event (edits keep before/after values), so the dashboard can show a full
scope history. Editing a task that an agent is working on is allowed: the task shows **spec changed**, and
the agent's next `log`/`publish`/`merge` prints what changed. The agent reads `context <task>`, adapts,
then runs `ack <task> <session>`. Pass `--expected-revision N` to refuse an edit if someone else changed
the task first (the dashboard always does this).

The board is the only list you edit. `backlog export` writes a generated, read-only Markdown copy for handoffs and for
people who do not use the dashboard; regenerate it instead of editing it (`--check` fails when it is stale).

## A task an agent can work on without guessing

A task is ready for an agent when it has a **description** (what and why, and what not to touch), at least one
**acceptance criterion** (checkable) and **owned paths**. The dashboard form shows what is missing and the copied
agent prompt includes the whole spec. Title-only tasks are allowed; they are flagged, not blocked.

- Claiming a thin task prints `UNDERSPECIFIED` with the gaps. The agent should ask its human, or draft the spec:
  `task edit <task> --draft --session <session> --description "..." --acceptance "..." --owns "..."`, then log a
  NOTE with its assumptions. The dashboard shows **spec drafted by agent** until a human clicks "Looks right" or
  edits it.
- An edit made by the owning session is not reported back to it. Anyone else's edit (a person in the
  dashboard, another agent, the same person from another session) prints `SPEC CHANGED` for the owner.
- The board is the source of truth. If `coordination/tasks/<id>.md` is changed in git after the task was
  registered, any command prints `SPEC FILE DIFFERS`, the task gets a **file differs** flag, and nothing is
  adopted silently. Resolve with `task adopt <task>` (take the file) or `task adopt <task> --keep-board`.
- `workflow.py check <task> <session>` prints only these notices and exits 3 if there is one. Agents run it
  before each commit and before `publish`; on a notice they re-read `context`, adapt, and `ack`.

## An agent session

```bash
scripts/claim.sh login felipe-login-a1         # unique session per agent window
git worktree add .worktrees/login -b feat/login main    # team mode: start from origin/main
python3 scripts/workflow.py context login      # the spec, acceptance criteria and owned paths
scripts/log.sh felipe-login-a1 login START "Implementing the form"
# ...commit small checkpoints...
scripts/publish.sh login felipe-login-a1       # team: push + draft PR; local: records the commit
scripts/log.sh felipe-login-a1 login PROGRESS "Form done, validation next"
# ...run the project checks, commit, publish again...
scripts/merge.sh login felipe-login-a1         # merges if the merge policy allows it, marks done
```

If the agent should not merge (or the policy refuses), hand off with `scripts/release.sh <task> <session>
review`. Give up a task with `release ... todo` or `release ... blocked`. A session can reclaim its own
review task to make more changes. Claims never expire on their own; logs are reports, not proof that a
process is running.

## Dependencies and overlap

- `depends_on` gates `claim` until dependencies are done (or cancelled). `claim --force` starts early and
  records that it did.
- Overlapping `owns` paths never block. Both active tasks get an **overlap** flag listing the paths.
  Resolve it by acknowledging (`flag resolve <task> <flag-id> --note "..."`), narrowing `owns`, or adding a
  dependency. Flags clear by themselves when one task stops being active. The check is a conservative
  directory-prefix comparison, so it may flag paths that turn out to be disjoint.

## Merging

`merge` requires a published checkpoint that matches the task branch, then applies the project policy
(`workflow.py settings merge_policy=...`):

| Policy | Agent may merge when |
| --- | --- |
| `auto` | the branch merges into the base without conflicts |
| `checks` (default) | no conflicts and checks pass: GitHub PR checks in team mode, or `check_command` locally |
| `approval` | as `checks`, and someone approved this exact checkpoint (`workflow.py approve <task>`) |

Team mode on GitHub marks the draft PR ready and runs `gh pr merge --<merge_method> --match-head-commit <sha>`.
Local mode (or `--no-pr`) merges in a scratch repository (`git merge --no-ff`, or `--squash` plus one
commit titled with the PR title), runs `check_command` if set, and then advances the base branch
(fast-forwarding a checked-out base only when Git can do so without touching local changes). Conflicts
and failed checks are refused and recorded as flags, so they show up on the board. `required_checks`
(see Repo rules) must have reported success under every policy; a required check that has not reported
yet counts as pending.

Merged by hand instead? `scripts/set-status.sh <task> done` verifies the published commit (or, for a
squash/rebase merge, the merge commit of the branch's merged GitHub PR) is in the base branch and marks
it done.

## Repo rules

Every repository has its own conventions: CI that only runs on `feature/**` branches, Jira keys in PR
titles, conventional commits, squash-only merges, required checks, files agents should not touch. Repo
rules put those on the board so agents follow them and the board flags work that does not.

```bash
workflow.py rules                                        # show templates, merge method, checks, rules
workflow.py settings branch_template="feature/{area}/{id}" pr_title_template="[{area}] {title}"
workflow.py settings merge_method=squash required_checks="ci / test,lint"
workflow.py rules add ci-branches --target branch --pattern "feature/**" --message "Actions only run here"
workflow.py rules add commits --target commit --pattern "^(feat|fix|docs|chore)(\(.+\))?: "
workflow.py rules add jira --target pr_title --match regex --pattern "^[A-Z]+-[0-9]+ " --severity block
workflow.py rules add no-ci --target paths --pattern ".github/**" --forbid --message "ask before changing CI"
workflow.py rules edit jira --severity warn               # change any field; rules remove <id>
workflow.py rules check [task]                            # what breaks a rule now (exit 3 on block)
workflow.py rules detect [--apply]                        # propose rules from GitHub (read-only by default)
```

- **Templates.** `branch_template` (`{id}` required, plus `{area}`, `{slug}`) names new tasks' branches;
  tasks that have not started follow template and title/area changes. `pr_title_template` (`{title}`,
  `{id}`, `{area}`, `{slug}`) titles pull requests and squash commits.
- **Rules** are declarative patterns, never commands. `target` is what is checked: `branch` and
  `pr_title` on the board as soon as a task exists or changes; `commit` (subjects since the base) and
  `paths` (changed files) when an agent publishes. `match` is `glob` (GitHub filter syntax: `*` stays in
  one segment, `**` crosses segments, a leading `!` excludes, the last matching pattern wins) or `regex`
  (a value passes when any pattern matches somewhere in it; Python/JavaScript-portable syntax only: no
  named groups, inline flags or `\A`/`\Z`). `--forbid` inverts it. `--areas` limits a rule to areas.
- **Severity.** `warn` (default) raises a `rule-<id>` flag on the task and prints `RULE` to the agent;
  `check` exits 3 so agents notice before committing. `block` additionally refuses: creating or editing a
  task into a broken branch/PR title, and publishing commits or paths that break the rule. Adding or
  tightening a rule never refuses existing tasks; they get flags. Board flags clear themselves when the
  task complies; publish-time flags clear on the next compliant publish.
- **Detection.** `rules detect` reads (through `gh`, read-only) the base branch's rulesets and branch
  protection (required checks, commit message patterns, linear history, merge methods, required reviews),
  the repository's rulesets (branch name patterns) and `.github/workflows/*.yml` triggers. It proposes
  settings and rules (`source: detected`) and explains findings, for example a workflow that only runs on
  pushes to `feature/**` while tasks use `feat/*`. `--apply` saves the proposal as ordinary board changes.
  Sources it cannot read (no admin access) are listed, not guessed.

## Settings and areas

```bash
workflow.py settings                                     # show
workflow.py settings merge_policy=auto check_command="npm test" stale_minutes=30 base=main
workflow.py settings merge_method=squash branch_template="feature/{id}"   # see Repo rules
workflow.py area set mobile --label "Mobile app" --color "#0F766E"
workflow.py area remove mobile                           # only when no open task uses it
```

Default areas: Agentforce, Web experience, Heroku, Experience Cloud, Salesforce platform, Other. Areas
color-code tasks on the board and in the dashboard.

## Salesforce orgs and deploys (optional)

For Salesforce projects that build in a shared org. The board knows the orgs, who is deploying through the kit,
and what the kit deployed from which commit; `workflow.py sf` runs the `sf` CLI on your machine (the dashboard
never does, and never holds org credentials). The board never looks inside the org: see "What the board cannot
see" below.

```bash
workflow.py sf org add flecha-uat --kind sandbox            # first org becomes default_org; sandboxes are shared
workflow.py sf org add "<SANDBOX_ALIAS>"                      # a placeholder is allowed; sf commands refuse it
workflow.py sf config area_orgs=agentforce:flecha-uat deploy_lock=warn dev_deploy_hours=24 prefix=FA_
workflow.py sf status                                         # orgs, locks, unmerged dev deploys, recent deploys
workflow.py sf validate --metadata ApexClass:FA_Router --tests FA_RouterTest   # check-only, records nothing
workflow.py sf deploy --dev --metadata ApexClass:FA_Router   # from a task branch, before merge
workflow.py sf deploy --manifest manifest/package.xml        # official: from the base branch, clean, up to date
workflow.py sf retrieve --metadata Flow:FA_Intake            # retrieve what you changed in the org UI
workflow.py sf lock [--reason ...] / sf unlock [--force]     # hold the org by hand (e.g. a manual change in Setup)
workflow.py sf log [--check]                                 # read-only docs/delivery/deploy-log.md from the board
```

- **Explicit scope, always** (`--metadata`, `--source-dir`, `--manifest`): source tracking is not reliable in a
  shared org. The org is `--org`, else the task area's org (`area_orgs`), else `default_org`.
- **Deploy**: lock the org on the board → check-only validation → confirmation (`--yes` skips it) → deploy →
  a deploy record (ok or failed) → unlock, even when the deploy fails. An official deploy refuses uncommitted
  changes, a branch other than the base, and a base that is behind or ahead of the remote. A dev deploy needs a
  task (`--task`, or the open task whose branch is checked out).
- **Deploy lock** (`deploy_lock`): one holder per org, like a claim. `warn` (default): someone else's lock can be
  taken over with `--take-over`, and the event records it. `block`: it cannot. `off`: deploys do not lock.
  Releasing someone else's lock needs `--force` and is recorded. The lock is a courtesy between people who deploy
  through the kit, not a guarantee (see below).
- **Flags**: `org` (ORG PLACEHOLDER) on tasks being worked on whose org is unset or a placeholder; `dev_deploy`
  (DEV DEPLOY NOT MERGED) after a dev deploy, due `dev_deploy_hours` later. It clears when the task is merged.
  Cancelling or reopening the task keeps it, because the code may still be in the org: resolve it by hand after
  reverting the org.
- `docs/delivery/deploy-log.md` is generated from the deploy records, like the backlog: never edit it by hand.

### What the board cannot see

- **Deploys outside the kit.** Deploys and retrieves made with plain `sf`, VS Code, change sets or Setup are not
  recorded and ignore the lock. The deploy log lists deploys made through the kit, not the org's history.
- **What is actually in the org.** The `dev_deploy` flag tracks the task, not the org: merging clears it without
  checking that the org matches `main`.
- **Org validity.** The placeholder check reads the alias text only. It cannot tell whether the org exists or
  whether your `sf` login works; `sf` reports that when you run a command.
- **Changes made in the org UI.** "Retrieve and commit org UI changes the same day" is a written rule for people;
  nothing tracks or enforces it.
- POC context templates (brief, glossary, open questions, guardrails, org inventory) ship in `salesforce-poc/`:
  `install-kit.sh --salesforce-poc <repo>` copies them (automatic when the repo has `sfdx-project.json`).

## Guarantees and limits

- Every change is a fast-forward commit; concurrent writers reload, re-check the rules and retry. Two
  people claiming the same task: exactly one wins. Nothing touches your checkout, branch or index.
- Offline commands fail; there is no silent fallback.
- Identity (`workflow.human`) is a label configured per clone, not authentication. Anyone with write
  access can bypass the helpers. Overlap flags are a coordination aid, not a security boundary.
- Schema v1 state (kit v1 team mode) must be upgraded once with `workflow.py migrate`; v1 clients refuse v2.
- The protocol is defined in `scripts/workflow.py` (`apply`, `detect_rules`, `render_backlog`,
  `render_deploy_log`) and replayed by other implementations through `fixtures/transitions.json`,
  `fixtures/detect.json`, `fixtures/backlog.json` and `fixtures/deploy_log.json`.
- Repo rules check what the kit sees (task branches, PR titles it creates, commits and files at publish).
  GitHub rulesets and branch protection remain the enforcement; rules make agents follow them up front.
