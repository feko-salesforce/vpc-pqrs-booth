# Data model

All data is synthetic. API names use the `VPC_` prefix (OQ-02). Owned by `pqrs-data-model` (Data 360 parts by
`d360-unification`).

## Case, record type `PQRS`

| Field | API name | Type | Semantics |
| --- | --- | --- | --- |
| Radicado | `VPC_Radicado__c` | Auto number `PQRS-{YYYY}-{000000}` | Shown to the citizen; the only ID the agent quotes |
| Tipo | `VPC_Tipo__c` | Picklist | Petición, Queja, Reclamo, Sugerencia, Denuncia |
| Entidad responsable | `VPC_Entidad_Responsable__c` | Lookup(Account, record type Entidad) | Routing target and Omni-Channel queue |
| Entidades participantes | `VPC_Entidades_Participantes__c` | Junction `VPC_Entidad_Participante__c` (Case, Account, Rol) | > 1 row triggers Slack coordination |
| Canal | `VPC_Canal__c` | Picklist | WhatsApp texto, WhatsApp voz, Web, Fallback |
| Fecha límite | `VPC_Fecha_Limite__c` | Date | Filing date + legal term for the type, in business days (OQ-07) |
| Resumen IA | `VPC_Resumen_IA__c` | Long text | Agent's summary of the request |
| Respuesta | `VPC_Respuesta__c` | Long text | Final answer sent to the citizen |
| Canal Slack | `VPC_Slack_Channel_Id__c` | Text | Set by slack-interop |
| Demo | `VPC_Es_Demo__c` | Checkbox | `true` on every record the demo creates; demo-reset only touches these |
| Status | `Status` | Picklist (PQRS process) | Radicada → En gestión → En coordinación → Respondida → Cerrada |

### Legal terms (placeholder until OQ-07 closes)

| Tipo | Term (business days) | Status |
| --- | --- | --- |
| Petición | 15 | TBD, Ley 1755 de 2015 general term |
| Queja | 15 | TBD |
| Reclamo | 15 | TBD |
| Sugerencia | 15 | TBD |
| Denuncia | 15 | TBD |

Terms live only in one Custom Metadata Type `VPC_Termino_Legal__mdt`; never hardcode them elsewhere.

## Entities

Account record type `Entidad`, three illustrative entities (names TBD, OQ-06). Working names until then:
**Entidad de Registro**, **Entidad de Subsidios**, **Entidad de Servicios**. One Omni-Channel queue per entity.

## Citizens

Person Accounts, keyed by `VPC_Tipo_Documento__c` + `VPC_Numero_Documento__c`. Synthetic only.

### Golden-path persona

| Attribute | Entity A (Registro) | Entity B (Subsidios) | Entity C (Servicios) |
| --- | --- | --- | --- |
| Name | María Fernanda Rojas Díaz | Maria F. Rojas | MARÍA FERNANDA ROJAS |
| Document | CC 1.0XX.XXX.XXX (synthetic) | same | same, without dots |
| Phone | +57 3XX XXX XXXX (demo phone) | old number | demo phone |
| Email | mf.rojas@example.com | — | mfrojas@example.com |
| Address | new address (Bogotá) | **old address** (root cause of the reclamo) | new address |

Exact values are set in `data/synthetic/` by pqrs-data-model; the demo phone number must be in the WhatsApp
allowlist. Plus 5 extra personas for variety.

## Data 360

| Layer | Content |
| --- | --- |
| Data streams | `VPC_Entidad_A`, `VPC_Entidad_B`, `VPC_Entidad_C` from `data/synthetic/entidad_{a,b,c}.csv` |
| DMOs | Individual, Contact Point Phone, Contact Point Email, Contact Point Address, Party Identification |
| Identity Resolution | Exact match on Party Identification (document type + number); fuzzy name + normalized phone/email |
| Output | Unified Individual consumed by the agent and by Act 2 |
| Optional | Calculated Insight `PQRS abiertas por ciudadano` |
