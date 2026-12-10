---
id: agent-pqrs
title: Agente PQRS (Agentforce Service Agent)
area: agentforce
branch: feat/agent-pqrs
depends_on: [pqrs-data-model, d360-unification]
owns:
  - "force-app/main/default/genAi*/**"
  - "force-app/main/default/bots/**"
  - "force-app/main/default/flows/**"
  - "force-app/main/default/classes/**"
  - "docs/agent/**"
---

# Agente PQRS (Agentforce Service Agent)

See `docs/PLAN.md` §4 (agent-pqrs).

## Acceptance criteria

- [ ] Topics Identificación, Radicar PQRS, Consultar estado, Resolver o escalar, as in `docs/PLAN.md` §3
- [ ] Golden path in `docs/agent/evals/golden/` passes 10/10 in Agentforce Testing Center
- [ ] Guardrails in `docs/agent/guardrails.md` enforced (no invented radicado, confirm before creating)
- [ ] Multi-entity case sets `VPC_Entidades_Participantes__c` (triggers Slack)

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/agent/spec.md`
- `docs/agent/guardrails.md`
