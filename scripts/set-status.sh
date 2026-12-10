#!/usr/bin/env bash
# Mark a task done after a manual merge: scripts/set-status.sh <task> done
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" set-status "$@"
