# Vicepresidencia de Colombia, booth demo "PQRS de punta a punta": brief

> Every statement has a source (listed at the end). What is not confirmed is marked **TBD** and registered in
> `docs/decisions/open-questions.md`. Source documents are not stored in the repository.

## What it is

A booth demo for the Vicepresidencia de Colombia's event on unblocking and modernizing the State. It tells a
complete story, from the platform vision to a real use case: a PQRS handled end to end as if it ran in
Colombia today. Source: account brief (S1).

## What the customer expects

1. Understand what Salesforce is and see public-sector references (United States, Brazil). (S1)
2. See Data 360 unify different entities into one data model and one citizen identity. (S1)
3. See AI agents handle the PQRS on WhatsApp, by voice and text, in the style of the Agentforce World Tour
   demo. (S1)
4. See entities coordinate the case in Slack: assignment, follow-up, joint answer (interoperability). (S1)

## Capabilities

| Capability | What it does | Source |
| --- | --- | --- |
| Booth story app | Acts 1–2 and the behind-the-scenes view of Act 3 | S1, S2 |
| Data 360 unification | 3 entity sources → one model → unified citizen profile | S1 |
| Agente PQRS on WhatsApp | Radicar, consultar, clasificar, enrutar, resolver o escalar; text and voice | S1, S2 |
| Slack interoperability | Channel per multi-entity case, assignment, joint answer | S1 |

## In scope and out of scope

| In scope | Out of scope / TBD |
| --- | --- |
| Synthetic citizens and entities, one golden-path PQRS | Real citizen data, real government integrations |
| Real WhatsApp number on a demo phone | WhatsApp *calling* into the agent (TBD, OQ-05) |
| ~5 minute repeatable loop with reset | Citizen web portal, analytics dashboards (roadmap) |

## Success criteria

- KPI: TBD (OQ-03). Proposed: the 5-minute loop runs without a failure through the event; visitors leave
  with the "one citizen, one view, one conversation" message.
- Who decides the POC succeeded, and how: TBD (OQ-03).

## Lessons from earlier attempts

| Lesson | Source |
| --- | --- |
| Agentforce World Tour demo format is the reference for Act 3 | S1 |

## Systems involved

- Org: new org to provision (OQ-01).
- Integrations: Meta WhatsApp Business Platform, Slack workspace (OQ-04), Data 360.

## Sources

- S1: account team brief, 2026-12-09: context, objective, narrative, PQRS flow.
- S2: planning session, 2026-12-09: real WhatsApp, booth web app, new org, < 2 weeks, ~5 min loop.
