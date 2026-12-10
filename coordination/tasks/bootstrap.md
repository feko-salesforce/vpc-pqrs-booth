---
id: bootstrap
title: Bootstrap context and tooling
area: other
branch: chore/bootstrap
depends_on: []
owns:
  - "*" # repo root config, docs/**, .cursor/**, coordination/**, scripts/**, placeholder packages
---

# bootstrap

Set up the repo so every later task starts from clear context. No feature code.

## Scope

- Salesforce DX project skeleton (`sfdx-project.json`, `force-app/`, `config/project-scratch-def.json` placeholder)
- `booth/` placeholder package (Vite + React + TypeScript, npm, Node 24) with lint, format, typecheck
- `.gitignore` (ignores `data/private/`, `.env`, `node_modules/`, `.worktrees/`, `.sf/`, `.sfdx/`) and `.env.example`
- Context docs: `AGENTS.md`, `docs/PRODUCT.md` (story and run of show), `docs/ARCHITECTURE.md`,
  `docs/DATA_MODEL.md`, `docs/agent/spec.md`, `docs/agent/guardrails.md`, golden eval G01, `docs/ROADMAP.md`,
  ADR-0001 (real WhatsApp + fallback), ADR-0002 (booth app offline), from `docs/PLAN.md`
- Cursor rules (`project.mdc`, `subagents.mdc`, `core.mdc` scoped to `force-app/**`) and `CLAUDE.md`
- Repo rules on the board: branch names, Conventional Commits, squash merge, required checks

## Acceptance criteria

- [ ] `npm ci && npm run check` pass in `booth/` on the empty skeleton; `sf project deploy validate` dry-run ready
- [ ] `.env`, `node_modules/`, `.worktrees/` are git-ignored
- [ ] All docs listed above exist and are consistent with `docs/PLAN.md`
- [ ] `python3 scripts/workflow.py board` lists every later task with title, area, branch, depends_on,
      owns, acceptance criteria and docs to read first
- [ ] The exact package manager command and runtime version are pinned in `AGENTS.md`
- [ ] No feature code

## Docs to read first

- `docs/PLAN.md` (full plan)
- `docs/context/project-brief.md`, `docs/decisions/open-questions.md`, `docs/decisions/risks-assumptions.md`
