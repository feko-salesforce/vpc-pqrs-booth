# Agent specification: Agente PQRS

> The single source of truth for expected behaviour. Owned by `agent-pqrs`.

## Role and scope

Agentforce Service Agent that serves citizens on WhatsApp (text and voice notes), in Spanish (Colombia), formal
"usted". It identifies the citizen, files (radica) a PQRS, reports its status, and resolves it or escalates it
to the responsible entity. It does not give legal advice beyond the PQRS process and never acts on data that
is not the identified citizen's.

## Topics and actions

| Topic | What it solves | Inputs | Actions | Owner |
| --- | --- | --- | --- | --- |
| Identificación | Who is the citizen | WhatsApp phone, document type + number | `VPC_Identificar_Ciudadano` (match Person Account), `VPC_Perfil_Unificado` (Data 360 Unified Individual) | agent-pqrs |
| Radicar PQRS | File a new PQRS | Free-text or transcribed voice description | Classify type and entities (LLM, validated against picklists), confirm with citizen, `VPC_Crear_PQRS` (returns radicado, deadline) | agent-pqrs |
| Consultar estado | Status of a PQRS | Radicado or "mis casos" | `VPC_Consultar_PQRS` | agent-pqrs |
| Resolver o escalar | Close quickly or hand off | Case + knowledge | Answer from Knowledge when it fully resolves; otherwise route to entity queue; > 1 entity sets participating entities (Slack) | agent-pqrs, slack-interop |

## Session variables

| Variable | Type | Written by | Read by |
| --- | --- | --- | --- |
| `ciudadanoId` | Person Account Id | Identificación | all topics |
| `perfilUnificado` | Summary object (entities, open cases, contact points) | Identificación | Radicar, Consultar |
| `canal` | `WhatsApp texto` / `WhatsApp voz` / `Fallback` | channel | Radicar |
| `radicadoActual` | Text | Radicar / Consultar | Consultar, Resolver |

## Escalation

- Multi-entity case → status `En coordinación`, Slack channel created (slack-interop), agent tells the citizen
  which entities participate and the deadline.
- Citizen asks for a person, or the agent cannot classify after 2 attempts → Omni-Channel to the entity queue
  (or a general queue), with the conversation summary.
- Answer approved in Salesforce/Slack → sent to WhatsApp as a session message (or an approved template outside
  the 24 h window, whatsapp-channel).

## Response budget

The first agent reply after "Hola" must arrive in under 5 s on stage; the unified profile lookup under 3 s (A-02).
