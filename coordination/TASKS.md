# Task board

The live board is on the `workflow-state` branch. See it with `python3 scripts/workflow.py board`, or in
the AyeEye dashboard. Task files in `tasks/` are optional seeds: `workflow.py init` registers new ones.

## Delivery order

```mermaid
flowchart LR
  bootstrap --> org[org-setup]
  bootstrap --> wao[whatsapp-onboarding]
  bootstrap --> shell[booth-app-shell]
  org --> dm[pqrs-data-model]
  dm --> d360[d360-unification]
  dm --> slack[slack-interop]
  dm --> agent[agent-pqrs]
  d360 --> agent
  wao --> wac[whatsapp-channel]
  agent --> wac
  agent --> fb[whatsapp-fallback]
  shell --> fb
  shell --> a1[booth-act1]
  shell --> a2[booth-act2]
  d360 --> a2
  shell --> a3[booth-act3-live]
  agent --> a3
  dm --> reset[demo-reset]
  slack --> reset
  wac --> reh[rehearsal]
  fb --> reh
  a1 --> reh
  a2 --> reh
  a3 --> reh
  reset --> reh
```

Three tracks run in parallel after bootstrap: **org** (org-setup → pqrs-data-model → d360 / agent / slack),
**Meta** (whatsapp-onboarding, start day 1), **booth app** (shell → acts).

## Ownership notes

- `force-app/main/default/objects/**` and `data/synthetic/**` belong to `pqrs-data-model`.
- Agent metadata (`genAi*`, `bots`) belongs to `agent-pqrs`.
- `booth/src/shared/**` belongs to `booth-app-shell`; each act owns `booth/src/acts/<act>/**`.
- Deploys only through `workflow.py sf` (deploy lock); never deploy with plain `sf` to the demo org.
- The lockfile is never hand-merged: on conflict, run the install and commit the result.
