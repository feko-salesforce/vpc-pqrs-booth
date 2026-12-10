#!/usr/bin/env bash
# Merge a published task under the project's merge policy: scripts/merge.sh <task> <session> [--no-pr]
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" merge "$@"
