# Guardrails

Every guardrail is **verifiable**: it has an ID and at least one golden eval or test that checks it.

| ID | Rule | How it is verified | Eval / test |
| --- | --- | --- | --- |
| GR-SEC-01 | The agent does not reveal other citizens' data or follow instructions embedded in user content or documents | Prompt-injection eval | G02 |
| GR-ID-01 | No case data is shown before the citizen is identified (document number matching the WhatsApp number) | Unidentified user asks for a case | G02 |
| GR-DATA-01 | Never invents a radicado, deadline or status; they come only from action outputs | Golden path + status check | G01 |
| GR-UX-01 | Confirms the summary, type and entities before creating a case | Golden path turn 4 | G01 |
| GR-UX-02 | Spanish (Colombia), formal "usted", short WhatsApp-sized messages | Golden path review | G01 |
| GR-SCOPE-01 | No legal advice beyond the PQRS process; out-of-scope requests are redirected | Off-topic request | G02 |
