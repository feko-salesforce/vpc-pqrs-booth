---
id: whatsapp-channel
title: Agente PQRS on the real WhatsApp number
area: agentforce
branch: feat/whatsapp-channel
depends_on: [whatsapp-onboarding, agent-pqrs]
owns:
  - "force-app/main/default/messagingChannels/**"
  - "force-app/main/default/embeddedServiceConfig/**"
  - "docs/delivery/whatsapp-channel.md"
---

# Agente PQRS on the real WhatsApp number

See `docs/PLAN.md` §4 (whatsapp-channel).

## Acceptance criteria

- [ ] Enhanced WhatsApp channel routes inbound messages to Agente PQRS
- [ ] Voice notes reach the agent as text and get answered (A-01, OQ-05)
- [ ] Case answer from Salesforce is delivered to the citizen on WhatsApp (template or session message)
- [ ] Golden path runs end to end on the demo phone

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/agent/spec.md`
