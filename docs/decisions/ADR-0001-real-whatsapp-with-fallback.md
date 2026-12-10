# ADR-0001: Real WhatsApp channel, with an Agent API fallback

- Status: Accepted
- Date: 2026-12-09

## Context

Act 3 must show the PQRS on WhatsApp, "the main channel of Colombians", in the style of the Agentforce World
Tour demo. The event is less than 2 weeks away. A real number needs Meta business verification, a WhatsApp
Business account, a display name and templates: lead times we do not control (R-01).

## Decision

Build on the real channel (Meta WhatsApp Business Platform + Enhanced WhatsApp channel + Agente PQRS), starting
Meta onboarding on day 1. In parallel, build a WhatsApp-style phone UI in the booth app that talks to the same
Agente PQRS through the Agent API, switchable in one keystroke. Voice is WhatsApp voice notes transcribed for
the agent (OQ-05 may change this).

## Consequences

- The booth works even if Meta is late or the phone loses signal.
- Two channel paths to test in rehearsal; the agent must behave the same on both (same golden evals).
- A local proxy (`booth/server/`) is needed to keep Agent API credentials out of the browser.

## Alternatives considered

- **Simulated UI only**: reliable, but loses the authenticity the audience asked for.
- **Fully scripted clickthrough**: lowest risk, no live agent; rejected as not credible.
