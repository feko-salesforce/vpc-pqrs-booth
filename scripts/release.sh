#!/usr/bin/env bash
# Hand off or give up a task: scripts/release.sh <task> <session> [review|blocked|todo]
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" release "$@"
