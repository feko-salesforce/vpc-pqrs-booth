---
id: d360-unification
title: Data 360 entity streams and identity resolution
area: data360
branch: feat/d360-unification
depends_on: [pqrs-data-model]
owns:
  - "force-app/main/default/dataStream*/**"
  - "force-app/main/default/mktDataModel*/**"
  - "docs/architecture/data360.md"
---

# Data 360 entity streams and identity resolution

See `docs/PLAN.md` §4 (d360-unification).

## Acceptance criteria

- [ ] 3 data streams ingested from `data/synthetic/`, mapped to Individual, Contact Point and Party Identification DMOs
- [ ] Identity Resolution ruleset unifies the golden-path citizen from 3 differing records into 1 Unified Individual
- [ ] Unified profile readable by Flow/agent action in under 3 s (A-02)
- [ ] Screenshots/IDs of the before/after recorded for booth-act2

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/architecture/data360.md`
