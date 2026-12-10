---
id: pqrs-data-model
title: PQRS case model, entities and synthetic personas
area: platform
branch: feat/pqrs-data-model
depends_on: [org-setup]
owns:
  - "force-app/main/default/objects/**"
  - "force-app/main/default/queues/**"
  - "force-app/main/default/layouts/**"
  - "data/synthetic/**"
  - "docs/DATA_MODEL.md"
---

# PQRS case model, entities and synthetic personas

See `docs/PLAN.md` §4 (pqrs-data-model).

## Acceptance criteria

- [ ] Case record type PQRS with the `VPC_` fields in `docs/PLAN.md` §3, deployed with `workflow.py sf deploy`
- [ ] 3 entity Accounts and one Omni-Channel queue per entity
- [ ] Synthetic personas (golden-path citizen María Fernanda Rojas plus 5 extras) and 3 entity source CSVs in `data/synthetic/`, no real data
- [ ] Legal deadline calculated per type

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/DATA_MODEL.md`
