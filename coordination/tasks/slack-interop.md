---
id: slack-interop
title: Inter-entity coordination in Slack
area: slack
branch: feat/slack-interop
depends_on: [pqrs-data-model]
owns:
  - "force-app/main/default/flows/VPC_Slack*/**"
  - "docs/architecture/slack.md"
---

# Inter-entity coordination in Slack

See `docs/PLAN.md` §4 (slack-interop).

## Acceptance criteria

- [ ] Multi-entity PQRS creates `#pqrs-<radicado>` with both entities' members invited and a case summary
- [ ] Assignment and follow-up visible in the channel; status updates sync to the Case
- [ ] Joint answer drafted in Slack writes `VPC_Respuesta__c` and moves the case to Respondida
- [ ] OQ-04 closed

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/architecture/slack.md`
