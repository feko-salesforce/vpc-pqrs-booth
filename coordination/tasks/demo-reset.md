---
id: demo-reset
title: Demo reset between booth loops
area: platform
branch: feat/demo-reset
depends_on: [pqrs-data-model, slack-interop]
owns:
  - "scripts/demo-reset/**"
  - "docs/delivery/demo-reset.md"
---

# Demo reset between booth loops

See `docs/PLAN.md` §4 (demo-reset).

## Acceptance criteria

- [ ] One command resets the golden-path cases, Slack channel and messaging session in under 60 s
- [ ] Idempotent; never deletes non-demo data
- [ ] Documented in `docs/delivery/demo-reset.md`

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
