#!/usr/bin/env bash
# Report activity: scripts/log.sh <session> <task> <START|PROGRESS|BLOCKED|DONE|NOTE|STOPPED> <message...>
[[ $# -ge 4 ]] || { echo "usage: log.sh <session> <task> <event> <message...>" >&2; exit 1; }
session="$1"; task="$2"; shift 2
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/workflow.py" log "$task" "$session" "$@"
