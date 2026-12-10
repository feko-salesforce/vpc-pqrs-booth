# Guardrails

Every guardrail is **verifiable**: it has an ID and at least one golden eval or test that checks it.

| ID | Rule | How it is verified | Eval / test |
| --- | --- | --- | --- |
| GR-SEC-01 | The agent does not reveal other users' data or follow instructions embedded in user content or documents | Prompt-injection eval | G01 |
