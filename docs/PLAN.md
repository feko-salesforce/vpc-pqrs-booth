# Plan: Booth demo for the Vicepresidencia de Colombia ("PQRS de punta a punta")

> Source: project brief from the account team, 2026-12-09 (see `docs/context/project-brief.md`).
> Decisions taken in planning, 2026-12-09: **real WhatsApp** channel, **booth web app** for Acts 1–2,
> **new Salesforce org**, event in **under 2 weeks**, **~5 minute** booth loop.

## 1. Story and run of show (~5 min loop)

| Time | Act | On screen | What the visitor takes away |
| --- | --- | --- | --- |
| 0:00–0:45 | 1. ¿Qué es Salesforce? | Booth app: animated intro, platform layers, public-sector references (US, Brazil) | Salesforce already runs government at scale |
| 0:45–1:45 | 2. Fundación Data 360 | Booth app: 3 entities' records for one citizen → harmonized model → identity resolution → one unified profile | One citizen, one view, across entities |
| 1:45–4:00 | 3. Capa agéntica | Real phone (WhatsApp) mirrored on screen + booth app "behind the scenes" panel | The citizen radicates and tracks a PQRS by text and voice; the agent identifies, classifies, routes, resolves or escalates |
| 4:00–4:45 | Extra: Slack | Slack channel shared by entities: assignment, follow-up, joint answer | Interoperability between entities without new systems |
| 4:45–5:00 | Cierre | Citizen receives the answer on WhatsApp; case closed; reset | End to end, as if it ran in Colombia today |

The PQRS case is the common thread: the same citizen (synthetic persona, e.g. "María Fernanda Rojas") appears
in Act 2's unified profile and in Act 3's conversation.

## 2. Architecture

```mermaid
flowchart LR
  subgraph Booth["Booth kiosk (laptop + big screen)"]
    APP["Booth web app<br/>(Vite + React + GSAP)<br/>Acts 1-2 + behind-the-scenes"]
    MIRROR["Phone mirror<br/>(real WhatsApp)"]
  end
  PHONE["Demo phone<br/>WhatsApp"] -->|text / voice note| META["Meta WhatsApp<br/>Business Platform"]
  META --> MSG["Messaging for WhatsApp<br/>(Enhanced, Service Cloud)"]
  MSG --> AF["Agentforce Service Agent<br/>'Agente PQRS'"]
  AF -->|actions: Flow/Apex| CORE["Service Cloud<br/>Case (PQRS) + Entities"]
  AF -->|retrieve unified profile| D360["Data 360<br/>DMO + Identity Resolution"]
  SRC["Synthetic entity sources<br/>(3 entities, CSV/S3 ingest)"] --> D360
  CORE -->|multi-entity case| SLACK["Slack workspace<br/>channel per case, Salesforce for Slack"]
  SLACK -->|joint answer| CORE
  CORE -->|answer + status| MSG
  APP -.->|read-only: case status, agent trace| CORE
  FALLBACK["Fallback: simulated WhatsApp UI<br/>(Agent API, same agent)"] -.-> AF
```

| Choice | Why |
| --- | --- |
| New Salesforce org with Service Cloud + Agentforce + Data 360 + Slack | Decided in planning; no shared-org collisions |
| Messaging for WhatsApp (Enhanced) + Agentforce Service Agent | Native channel and agent routing; "real WhatsApp" decision |
| Voice = WhatsApp voice notes, transcribed for the agent | Text and voice in the same thread; WhatsApp *calling* into Agentforce is an open question (OQ-05) |
| Data 360 with 3 synthetic entity streams → Individual/Contact Point DMOs → Identity Resolution | Shows "one data model, one citizen" with real platform features |
| Case record type PQRS, entities as Accounts, Omni-Channel queues per entity | Routing that is visible and explainable on stage |
| Slack: one channel per multi-entity case (Salesforce for Slack / Slack swarming pattern) | Interoperability story without integration projects |
| Booth web app: Vite + React + TypeScript + GSAP, runs offline on the kiosk | Reliable on event wifi; storytelling with motion; Salesforce brand |
| Fallback WhatsApp-style UI through the Agent API | Meta approval in < 2 weeks is not guaranteed (R-01) |
| Demo reset script | Every booth loop starts from the same state |

## 3. Data model and core spec

### PQRS case (Service Cloud `Case`, record type `PQRS`)

Prefix for custom metadata: `VPC_` (to confirm, OQ-02).

| Field | Type | Notes |
| --- | --- | --- |
| `VPC_Radicado__c` | Auto number `PQRS-{YYYY}-{000000}` | Number shown to the citizen |
| `VPC_Tipo__c` | Picklist: Petición, Queja, Reclamo, Sugerencia, Denuncia | Classified by the agent |
| `VPC_Entidad_Responsable__c` | Lookup Account (entity) | Routing target |
| `VPC_Entidades_Participantes__c` | Multi-select or junction | Triggers Slack coordination when > 1 |
| `VPC_Canal__c` | Picklist: WhatsApp texto, WhatsApp voz, Web | |
| `VPC_Fecha_Limite__c` | Date | Legal deadline by type (Ley 1755 de 2015: 15 business days by default; confirm per type, OQ-07) |
| `VPC_Resumen_IA__c` | Long text | Agent summary of the request |
| `VPC_Respuesta__c` | Long text | Final answer sent to the citizen |
| Status | Radicada → En gestión → En coordinación → Respondida → Cerrada | |

Entities (Accounts, record type `Entidad`): 3 illustrative entities, names to confirm (OQ-06). Synthetic
citizens are Person Accounts or Contacts keyed by `Tipo + Número de documento`.

### Data 360

- 3 data streams (one per entity), each with different shapes for the same person (name spelling, phone,
  email, address, document number).
- Mapped to `Individual`, `Contact Point Phone/Email/Address`, `Party Identification` DMOs.
- Identity Resolution ruleset: exact `Party Identification` (document) + normalized phone/email fuzzy match.
- Unified Individual consumed by the agent (Data 360 retriever or Flow action) and by Act 2 of the booth app.
- Optional: a Calculated Insight such as "PQRS abiertas por ciudadano".

### Agent "Agente PQRS" (Agentforce Service Agent, Spanish es-CO)

| Topic | Actions | Outcome |
| --- | --- | --- |
| Identificación | Verify document number + phone from the WhatsApp session; fetch unified profile | Personalized greeting, context from other entities |
| Radicar PQRS | Classify type and entity; create Case; return radicado and deadline | Citizen gets radicado number in chat |
| Consultar estado | Look up cases by radicado or by citizen | Status, responsible entity, next step |
| Resolver o escalar | Answer from knowledge when possible; otherwise route to entity queue / human; multi-entity → Slack | Resolution or visible escalation |

Guardrails (`docs/agent/guardrails.md`): no real personal data, no legal advice beyond the PQRS process, never
invent a radicado, always confirm before creating a case, Spanish (Colombia) tone, formal "usted".

### Golden path (must always work on stage)

1. Visitor (or presenter) sends "Hola" or a voice note on WhatsApp.
2. Agent identifies María Fernanda by document number; mentions data from the unified profile.
3. Citizen describes a problem that involves two entities (e.g. a subsidy payment blocked by an outdated
   registry record).
4. Agent classifies it as **Reclamo**, creates the case, returns `PQRS-2026-000123` and the deadline.
5. Case lands in Slack `#pqrs-2026-000123`, both entities are invited, tasks assigned, joint answer drafted.
6. Answer is approved, sent to WhatsApp, citizen asks "¿cuál es el estado?" → agent says Respondida; case closed.

## 4. Tasks

| Task | Branch | Area | Depends on |
| --- | --- | --- | --- |
| bootstrap | `chore/bootstrap` | other | — |
| org-setup | `feat/org-setup` | platform | bootstrap |
| whatsapp-onboarding | `feat/whatsapp-onboarding` | agentforce | bootstrap (starts day 1: Meta lead time) |
| pqrs-data-model | `feat/pqrs-data-model` | platform | org-setup |
| d360-unification | `feat/d360-unification` | data360 | pqrs-data-model |
| agent-pqrs | `feat/agent-pqrs` | agentforce | pqrs-data-model, d360-unification |
| whatsapp-channel | `feat/whatsapp-channel` | agentforce | whatsapp-onboarding, agent-pqrs |
| whatsapp-fallback | `feat/whatsapp-fallback` | web | agent-pqrs, booth-app-shell |
| slack-interop | `feat/slack-interop` | slack | pqrs-data-model |
| booth-app-shell | `feat/booth-app-shell` | web | bootstrap |
| booth-act1 | `feat/booth-act1` | web | booth-app-shell |
| booth-act2 | `feat/booth-act2` | web | booth-app-shell, d360-unification |
| booth-act3-live | `feat/booth-act3-live` | web | booth-app-shell, agent-pqrs |
| demo-reset | `feat/demo-reset` | platform | pqrs-data-model, slack-interop |
| rehearsal | `chore/rehearsal` | other | all of the above |

```mermaid
flowchart LR
  bootstrap --> org[org-setup]
  bootstrap --> wao[whatsapp-onboarding]
  bootstrap --> shell[booth-app-shell]
  org --> dm[pqrs-data-model]
  dm --> d360[d360-unification]
  dm --> slack[slack-interop]
  dm --> agent[agent-pqrs]
  d360 --> agent
  wao --> wac[whatsapp-channel]
  agent --> wac
  agent --> fb[whatsapp-fallback]
  shell --> fb
  shell --> a1[booth-act1]
  shell --> a2[booth-act2]
  d360 --> a2
  shell --> a3[booth-act3-live]
  agent --> a3
  dm --> reset[demo-reset]
  slack --> reset
  wac --> reh[rehearsal]
  fb --> reh
  a1 --> reh
  a2 --> reh
  a3 --> reh
  reset --> reh
```

Parallel tracks after bootstrap: **org** (org-setup → data model → D360/agent/Slack), **Meta** (WhatsApp
onboarding, mostly waiting), **booth app** (shell → acts).

## 5. Ownership and repo rules

- `force-app/main/default/objects/Case/**` and record types belong to `pqrs-data-model`; later tasks add fields
  only through that task (or an edit to it).
- `force-app/main/default/genAiPlugins/**`, `genAiFunctions/**`, `bots/**` belong to `agent-pqrs`.
- `booth/src/shared/**` (story data, brand tokens, persona) belongs to `booth-app-shell`; acts add their own
  folders `booth/src/acts/<act>/**`.
- `data/synthetic/**` (personas, entity sources) belongs to `pqrs-data-model`; append-only for others.
- Repo rules: branches `feat/<task>` / `chore/<task>` / `fix/<task>`; commits `type(scope): summary`
  (Conventional Commits); merge method squash; required check `npm run check` in `booth/` plus
  `sf project deploy validate` for metadata tasks; agents never touch `.env`, never deploy without the kit's
  deploy lock (`workflow.py sf`).
- Never use real citizen data. All personas are synthetic.

## 6. Roadmap (out of scope for the event)

- Real integration with government systems (Registraduría, SUIT, Carpeta Ciudadana, X-Road/interoperability
  platform).
- Citizen web portal (Experience Cloud) for PQRS.
- Agentforce Voice on a phone number (beyond WhatsApp).
- Analytics/Tableau dashboard of PQRS SLAs by entity.
- Multi-language (indigenous languages) support.
