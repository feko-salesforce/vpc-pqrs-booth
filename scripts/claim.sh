#!/usr/bin/env bash
# Claim a task for an agent session: scripts/claim.sh <task> <session> [--force]
# Overlapping owned paths are flagged, not refused. --force starts before dependencies are done.
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" claim "$@"
