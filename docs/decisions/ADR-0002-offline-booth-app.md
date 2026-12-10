# ADR-0002: Booth story app as an offline web app

- Status: Accepted
- Date: 2026-12-09

## Context

Acts 1–2 need storytelling with motion and must loop unattended. Event wifi is unreliable (R-03).

## Decision

A Vite + React + TypeScript + GSAP app in `booth/`, built once and served from the kiosk laptop. All assets are
bundled. Live data (Act 3 side panel) is optional and degrades to a scripted timeline when offline.

## Consequences

- Acts 1–2 never depend on the network or the org.
- Content (references, entity names) is code: changes need a rebuild, and content freeze is before rehearsal.

## Alternatives considered

- **Slide deck**: quicker, but weaker for an unattended booth loop and for the Data 360 interaction.
- **Live org only**: authentic, but Setup screens are not booth-friendly and depend on wifi.
