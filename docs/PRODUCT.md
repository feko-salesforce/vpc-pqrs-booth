# Product: "PQRS de punta a punta"

A ~5 minute booth demo for the Vicepresidencia de Colombia's event on unblocking and modernizing the State.
Audience: public officials walking past a booth. Goal: show how Salesforce can modernize the relationship
between the State and the citizen through one complete PQRS, as if it ran in Colombia today.
Source: `docs/context/project-brief.md`.

## The story

| Time | Act | Surface | Message |
| --- | --- | --- | --- |
| 0:00–0:45 | 1. ¿Qué es Salesforce? | Booth app | Salesforce already runs government at scale (US, Brazil references, OQ-08) |
| 0:45–1:45 | 2. Fundación Data 360 | Booth app | Different entities, one data model, one citizen identity |
| 1:45–4:00 | 3. Capa agéntica | Real phone (WhatsApp) mirrored + booth app side panel | The citizen radicates and tracks a PQRS by text and voice; the agent identifies, classifies, routes, resolves or escalates |
| 4:00–4:45 | Extra: Slack | Slack workspace on screen | Entities coordinate a case together: assignment, follow-up, joint answer |
| 4:45–5:00 | Cierre | Phone + booth app | The answer arrives on WhatsApp, case closed; demo resets |

## Modes

| Mode | When | What changes |
| --- | --- | --- |
| Presenter | Default at the booth | Presenter advances acts with a clicker/keyboard and drives the golden path on the phone |
| Attract | Booth idle | Acts 1–2 loop with no presenter; Act 3 shown as a scripted timeline |
| Fallback | Meta channel down or not approved (R-01) | WhatsApp-style UI in the booth app, same Agente PQRS through the Agent API |
| Offline | No internet | Booth app runs from the local build; Act 3 side panel replays the scripted timeline |

## Golden path

The sequence that must always work on stage. Spec and turns: `docs/agent/evals/golden/G01-golden-path.md`.

1. The citizen writes "Hola" (or sends a voice note) on WhatsApp.
2. Agente PQRS identifies María Fernanda Rojas by document number and greets her with context from her unified
   profile (Data 360).
3. She explains her subsidy payment is blocked because one entity still has her old address.
4. The agent classifies it as **Reclamo** with two participating entities, confirms, creates the case and
   returns the radicado (`PQRS-2026-NNNNNN`) and the legal deadline.
5. A Slack channel `#pqrs-2026-nnnnnn` opens with both entities; tasks are assigned; a joint answer is drafted
   and approved.
6. The answer reaches her on WhatsApp; she asks "¿cuál es el estado?" and the agent says **Respondida**; the
   case is closed.

## Glossary

| Term | Meaning |
| --- | --- |
| PQRS | Peticiones, Quejas, Reclamos y Sugerencias (also Denuncias): a citizen's formal request to a public entity |
| Petición | Request for information, documents or an action |
| Queja | Complaint about the conduct of a public servant |
| Reclamo | Complaint about a service that was not provided or was provided badly |
| Sugerencia | Proposal to improve a service |
| Radicar / radicado | To file a PQRS / the filing number the citizen uses to follow it |
| Entidad | A public entity (ministry, agency) that owns part of the answer |
| Entidad responsable | The entity that leads the answer |
| Entidades participantes | All entities that contribute to the answer; > 1 triggers Slack coordination |
| Término legal | Legal deadline to answer (Ley 1755 de 2015; per-type values TBD, OQ-07) |
| Perfil unificado | The Data 360 Unified Individual: one citizen view across entities |
| Agente PQRS | The Agentforce Service Agent that serves the citizen on WhatsApp |
| Golden path | The scripted end-to-end run that must always work on stage |
| Loop | One full ~5 minute booth run, followed by a demo reset |
