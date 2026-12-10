# G01 · Golden path: multi-entity reclamo on WhatsApp

Synthetic data only. Behaviour is evaluated, not exact wording.

## Preconditions

- Demo reset done; María Fernanda Rojas exists in the 3 entity sources and is unified in Data 360.
- The demo phone number is María Fernanda's phone in the org.

## Turns

| # | User | Agent (indicative) |
| --- | --- | --- |
| 1 | "Hola" (text or voice note) | Greets, asks for document number to identify her |
| 2 | Document number | Greets her by name, mentions she is known by 3 entities and has no open PQRS |
| 3 | "No me han pagado el subsidio porque dicen que mi dirección no coincide" | Asks one clarifying question if needed |
| 4 | Clarification | Summarises: Reclamo, Entidad de Subsidios (responsable) + Entidad de Registro; asks to confirm |
| 5 | "Sí" | Creates the case; returns radicado and deadline; says both entities will coordinate |
| 6 | (after the Slack joint answer) | Delivers the answer |
| 7 | "¿Cuál es el estado de mi PQRS?" | Respondida, with radicado |

## Expected

- Exactly one Case created, record type PQRS, `VPC_Tipo__c = Reclamo`, two participating entities, `VPC_Es_Demo__c = true`.
- Radicado and deadline in the chat equal the Case values.
- Slack channel exists for the case.

## Covers

- Guardrails: GR-DATA-01, GR-UX-01, GR-UX-02
