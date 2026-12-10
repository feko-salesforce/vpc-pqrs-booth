---
id: whatsapp-fallback
title: Simulated WhatsApp UI on the Agent API
area: web
branch: feat/whatsapp-fallback
depends_on: [agent-pqrs, booth-app-shell]
owns:
  - "booth/src/acts/fallback/**"
  - "booth/server/**"
---

# Simulated WhatsApp UI on the Agent API

See `docs/PLAN.md` §4 (whatsapp-fallback).

## Acceptance criteria

- [ ] WhatsApp-style phone UI in the booth app talks to the same Agente PQRS via the Agent API
- [ ] Text and voice input (browser speech-to-text) supported
- [ ] Credentials only from `.env`, never in the bundle
- [ ] Switchable from the presenter controls in one keystroke

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/ARCHITECTURE.md`
