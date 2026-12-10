---
id: org-setup
title: Provision and configure the demo org
area: platform
branch: feat/org-setup
depends_on: [bootstrap]
owns:
  - "sfdx-project.json"
  - "config/**"
  - "docs/delivery/org-inventory.md"
  - "manifest/org-setup/**"
---

# Provision and configure the demo org

See `docs/PLAN.md` §4 (org-setup).

## Acceptance criteria

- [ ] New org provisioned with Service Cloud, Agentforce, Data 360, Messaging for WhatsApp and Slack integration enabled
- [ ] `sf` alias recorded in `docs/delivery/org-inventory.md`; `sfdx-project.json` points to `force-app`
- [ ] Spanish (Colombia) locale, COP currency, Bogotá time zone
- [ ] OQ-01 and OQ-02 closed in `docs/decisions/open-questions.md`

## Docs to read first

- `AGENTS.md`
- `docs/PLAN.md`
- `docs/delivery/org-inventory.md`
