# Docs index

The bootstrap task writes these from the plan. Every task file points at the 2 to 4 that matter for it, so
no agent has to read them all. Keep them true: behavior changes update the doc in the same branch.

| Doc                    | Contains                                                                                   |
| ---------------------- | ------------------------------------------------------------------------------------------ |
| `PRODUCT.md`           | What the product does, for whom, features, modes, glossary of every domain term            |
| `ARCHITECTURE.md`      | Components, data flow (mermaid), process boundaries, **file ownership map** per task        |
| `<CORE>.md`            | The most important spec: formats, formulas, constants (one section of named constants), invariants, versioning. The longest and most precise doc |
| `DATA_MODEL.md`        | Tables/collections, fields, enums and their semantics, derived definitions                 |
| `<OTHER_SPEC>.md`      | One per subsystem that needs a contract (e.g. agent/prompt catalog with schemas, onboarding flow) |
| `ROADMAP.md`           | Ideas explicitly out of scope for now (a fence against scope creep)                        |
| `PLAN.md`              | Copy of the original plan, for reference                                                   |
| `decisions/`           | ADRs: why we chose X over Y                                                                |

Writing guidance:

- Define every domain term once in `PRODUCT.md`, and use it the same way everywhere.
- Put numbers in one place (`<CORE>.md` constants section) and forbid hardcoding them elsewhere.
- Prefer tables and exact field names over prose for anything an agent will implement.
- Mark what must **never** happen (sends without consent, training on the wrong data, dropping a guard)
  as explicit invariants; agents follow invariants better than intentions.
