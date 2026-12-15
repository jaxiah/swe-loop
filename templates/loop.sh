#!/usr/bin/env bash
# Run from anywhere; copy this file beside the task's loop.md first.
set -eu
if [[ $# -lt 2 || ! $1 =~ ^[1-9][0-9]*$ ]]; then
    echo 'Usage: bash loop.sh N AGENT [ARG ...] (prompt appended)' >&2; exit 2
fi
n=$1; shift
task=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
prompt_task=$task
case "$OSTYPE" in
    msys*|cygwin*) prompt_task=$(cygpath -m -- "$task") ;;
esac
cd -- "$task/../../.." # <checkout>/.swe-loop/tasks/<task>
for ((i=1; i<=n; i++)); do
    if [[ -e "$task/STOP.md" ]]; then
        printf '[swe-loop] batch used=%s/%s reason=stop_file\n' "$((i-1))" "$n" >&2
        exit 0
    fi
    prompt=$(printf 'Task workspace: %s\n\n' "$prompt_task"; cat -- "$task/loop.md")
    printf '[swe-loop] invocation %s/%s\n' "$i" "$n" >&2
    start=$SECONDS
    code=0
    "$@" "$prompt" || code=$?
    printf '[swe-loop] result invocation=%s/%s exit=%s elapsed_s=%s\n' "$i" "$n" "$code" "$((SECONDS-start))" >&2
    if ((code != 0)); then
        printf '[swe-loop] batch used=%s/%s reason=backend_error\n' "$i" "$n" >&2
        exit "$code"
    fi
done
reason=budget
if [[ -e "$task/STOP.md" ]]; then reason=stop_file; fi
printf '[swe-loop] batch used=%s/%s reason=%s\n' "$n" "$n" "$reason" >&2
