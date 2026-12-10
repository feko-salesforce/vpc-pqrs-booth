# Docs index

The bootstrap task writes these from the plan. Every task file points at the 2 to 4 that matter for it, so
no agent has to read them all. Keep them true: behavior changes update the doc in the same branch.

| Doc                    | Contains                                                                                   |
| ---------------------- | ------------------------------------------------------------------------------------------ |
| `PRODUCT.md`           | What the product does, for whom, features, modes, glossary of every domain term            |
| `ARCHITECTURE.md`      | Components, data flow (mermaid), process boundaries, **file ownership map** per task        |
| `agent/spec.md`        | The most important spec: Agente PQRS topics, actions, variables, escalation; `agent/guardrails.md` and `agent/evals/golden/` |
| `DATA_MODEL.md`        | Tables/collections, fields, enums and their semantics, derived definitions                 |
| `architecture/*.md`    | Data 360 and Slack designs (written by their tasks); `context/` brief, glossary, team; `delivery/` org inventory, deploy log |
| `ROADMAP.md`           | Ideas explicitly out of scope for now (a fence against scope creep)                        |
| `PLAN.md`              | Copy of the original plan, for reference                                                   |
| `decisions/`           | ADRs: why we chose X over Y                                                                |

Writing guidance:

- Define every domain term once in `PRODUCT.md`, and use it the same way everywhere.
- Put numbers in one place (`DATA_MODEL.md` and the `VPC_Termino_Legal__mdt` metadata) and forbid hardcoding them elsewhere.
- Prefer tables and exact field names over prose for anything an agent will implement.
- Mark what must **never** happen (sends without consent, training on the wrong data, dropping a guard)
  as explicit invariants; agents follow invariants better than intentions.
