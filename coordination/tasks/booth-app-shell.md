---
id: booth-app-shell
title: Booth web app shell
area: web
branch: feat/booth-app-shell
depends_on: [bootstrap]
owns:
  - "booth/package.json"
  - "booth/src/shared/**"
  - "booth/src/app/**"
  - "booth/index.html"
  - "booth/vite.config.*"
---

# Booth web app shell

See `docs/PLAN.md` §4 (booth-app-shell).

## Acceptance criteria

- [ ] Vite + React + TypeScript + GSAP app in `booth/`, `npm run check` passes
- [ ] Act navigation (keyboard/clicker), presenter controls, attract loop when idle
- [ ] Salesforce brand tokens and the synthetic persona as shared story data
- [ ] Runs fully offline from a local build

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/ARCHITECTURE.md`
