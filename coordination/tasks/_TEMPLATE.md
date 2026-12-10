---
id: <task-id>
title: <Short human title>
area: <agentforce | web | heroku | experience-cloud | platform | other>
branch: feat/<task-id>
depends_on: [<other-task-id>]
owns:
  - <path/glob/this/task/may/edit/**>
  - <path/to/its/tests/**>
---

# <Short human title>

<One or two sentences: what this task delivers and why it exists.>

<!-- Optional seed: `workflow.py init` registers this task on the board, then the board is authoritative.
You can create tasks directly instead: workflow.py task add <id> --title ... --area ... -->

## Acceptance criteria

- [ ] <Observable behavior 1, precise enough to verify>
- [ ] <Observable behavior 2; name the invariants that must hold>
- [ ] Tests: <what is covered; external services mocked>
- [ ] Docs updated: <which docs describe this behavior>

## Docs to read first

- `AGENTS.md`
- `docs/<MOST RELEVANT>.md`
