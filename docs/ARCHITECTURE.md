# Architecture

## Components

| Component | Tech | Owner task(s) |
| --- | --- | --- |
| Demo org | Service Cloud, Agentforce, Data 360, Messaging for WhatsApp, Slack integration | org-setup |
| PQRS case model | `Case` record type PQRS, `VPC_` fields, entity Accounts, Omni-Channel queues | pqrs-data-model |
| Data 360 | 3 entity data streams → Individual / Contact Point / Party Identification DMOs → Identity Resolution | d360-unification |
| Agente PQRS | Agentforce Service Agent, topics + Flow/Apex actions | agent-pqrs |
| WhatsApp channel | Meta WhatsApp Business Platform + Enhanced WhatsApp channel in Salesforce | whatsapp-onboarding, whatsapp-channel |
| Slack coordination | Channel per multi-entity case, Salesforce for Slack, Flow automation | slack-interop |
| Booth web app | Vite + React + TypeScript + GSAP, offline build, presenter controls | booth-app-shell, booth-act1/2/3-live |
| Local proxy | Small Node server in `booth/server/` for Agent API and read-only org calls; reads `.env` | whatsapp-fallback, booth-act3-live |
| Demo reset | Script that restores the golden-path state between loops | demo-reset |

## Data flow

```mermaid
flowchart LR
  PHONE["Demo phone<br/>WhatsApp"] -->|text / voice note| META["Meta WhatsApp<br/>Business Platform"]
  META --> MSG["Enhanced WhatsApp channel"]
  MSG --> AF["Agente PQRS"]
  AF -->|Flow/Apex actions| CASE["Case (PQRS)<br/>+ entity queues"]
  AF -->|unified profile| D360["Data 360<br/>Unified Individual"]
  SRC["data/synthetic/<br/>3 entity sources"] -->|ingest| D360
  CASE -->|> 1 entity| SLACK["Slack<br/>#pqrs-radicado"]
  SLACK -->|joint answer| CASE
  CASE -->|answer + status| MSG --> META --> PHONE
  subgraph Kiosk
    APP["Booth app"] --> PROXY["booth/server proxy"]
    FB["Fallback phone UI"] --> PROXY
  end
  PROXY -.->|Agent API| AF
  PROXY -.->|read-only| CASE
```

## Process boundaries

- The browser never holds credentials. `booth/server/` binds to `127.0.0.1` only and reads `.env`.
- The booth app reads the org **read-only**; the only writes come from the agent's actions and Slack flows.
- WhatsApp traffic never passes through the kiosk; the phone uses its own mobile data.
- All metadata changes go through `workflow.py sf` with an explicit scope and the deploy lock.

## File ownership map

| Path | Owner task | Others may |
| --- | --- | --- |
| repo root config, `docs/**` (initial), `.cursor/**`, `coordination/**`, `scripts/*.sh`, `scripts/workflow.py` | bootstrap | update docs they affect |
| `sfdx-project.json`, `config/**`, `docs/delivery/org-inventory.md` | org-setup | read |
| `force-app/main/default/objects/**`, `queues/**`, `layouts/**`, `data/synthetic/**`, `docs/DATA_MODEL.md` | pqrs-data-model | append synthetic rows |
| `force-app/main/default/dataStream*/**`, `mktDataModel*/**`, `docs/architecture/data360.md` | d360-unification | read |
| `force-app/main/default/genAi*/**`, `bots/**`, `flows/**` (agent), `classes/**`, `docs/agent/**` | agent-pqrs | add evals |
| `force-app/main/default/messagingChannels/**`, `embeddedServiceConfig/**` | whatsapp-channel | read |
| `force-app/main/default/flows/VPC_Slack*/**`, `docs/architecture/slack.md` | slack-interop | read |
| `booth/package.json`, `booth/src/shared/**`, `booth/src/app/**`, `booth/index.html`, `booth/vite.config.*` | booth-app-shell | add dependencies (log a NOTE) |
| `booth/src/acts/<act>/**` | booth-act1, booth-act2, booth-act3-live, whatsapp-fallback | — |
| `booth/server/**` | whatsapp-fallback | booth-act3-live adds read-only routes |
| `scripts/demo-reset/**` | demo-reset | — |
| `docs/delivery/run-of-show.md`, `docs/delivery/backup/**` | rehearsal | — |
