# Risks and assumptions

Impact / probability: 🔴 high · 🟡 medium · 🟢 low.

## Risks

| ID | Risk | Impact | Prob | Mitigation | Source |
| --- | --- | --- | --- | --- | --- |
| R-01 | Meta business verification / WhatsApp number approval not done before the event | 🔴 | 🟡 | Start `whatsapp-onboarding` on day 1; `whatsapp-fallback` uses the same agent through the Agent API | Planning |
| R-02 | New org provisioning or feature enablement (Data 360, Agentforce) takes days | 🔴 | 🟡 | Request org on day 1; build booth app in parallel | Planning |
| R-03 | Event wifi unreliable | 🔴 | 🟡 | Booth app runs offline; phone on its own mobile data; recorded backup video of the loop | Planning |
| R-04 | Live LLM answers drift from the script on stage | 🟡 | 🟡 | Golden-path evals, guardrails, rehearsal; presenter drives the golden path | Planning |
| R-05 | Demo state leaks between visitors | 🟡 | 🔴 | `demo-reset` script between loops | Planning |
| R-06 | Using real entity names or references without clearance | 🟡 | 🟡 | OQ-06, OQ-08 before content freeze | Planning |

## Assumptions

| ID | Assumption | How it is validated | Status |
| --- | --- | --- | --- |
| A-01 | Messaging for WhatsApp supports voice notes reaching the agent as transcribed text | Spike in `whatsapp-channel` | Open |
| A-02 | Data 360 unified profile can be read by the agent in the conversation time budget (< 3 s) | Spike in `agent-pqrs` | Open |
