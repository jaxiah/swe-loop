#!/usr/bin/env bash
# Run from anywhere; copy this file beside the task's loop.md first.
set -eu
if [[ $# -lt 2 || ! $1 =~ ^[1-9][0-9]*$ ]]; then
    echo 'Usage: bash loop.sh N AGENT [ARG ...] (prompt appended)' >&2; exit 2
fi
n=$1; shift
task=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd -- "$task/../../.." # <checkout>/.swe-loop/tasks/<task>
for ((i=1; i<=n; i++)); do
    [[ ! -e "$task/STOP.md" ]] || break
    prompt=$(printf 'Task workspace: %s\n\n' "$task"; cat -- "$task/loop.md")
    printf '[swe-loop] invocation %s/%s\n' "$i" "$n" >&2
    "$@" "$prompt"
done
