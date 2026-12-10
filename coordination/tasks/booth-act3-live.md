---
id: booth-act3-live
title: Act 3: behind-the-scenes live view
area: web
branch: feat/booth-act3-live
depends_on: [booth-app-shell, agent-pqrs]
owns:
  - "booth/src/acts/act3/**"
---

# Act 3: behind-the-scenes live view

See `docs/PLAN.md` §4 (booth-act3-live).

## Acceptance criteria

- [ ] Side panel next to the phone mirror shows, live: citizen identified, unified profile, classification, routing, Slack coordination, answer
- [ ] Reads the case and agent progress from the org (read-only); degrades to a scripted timeline if offline
- [ ] Matches the golden path in `docs/PLAN.md` §3

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/agent/spec.md`
