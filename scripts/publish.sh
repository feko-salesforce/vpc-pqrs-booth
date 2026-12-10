#!/usr/bin/env bash
# Publish a committed checkpoint (push + draft PR in team mode): scripts/publish.sh <task> <session> [--no-pr]
# Commit deliberately first; this never stages or commits files.
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" publish "$@"
