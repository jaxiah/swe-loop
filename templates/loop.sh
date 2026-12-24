#!/usr/bin/env bash
# Thin wrapper around loop.py. Copy into <checkout>/.swe-loop/ beside loop.py and loop.md.
set -eu
dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
py=
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        py=$candidate
        break
    fi
done
if [[ -z $py ]]; then
    echo '[swe-loop] Python 3.10+ (python3 or python) is required' >&2
    exit 2
fi
script="$dir/loop.py"
args=("$@")
case "${OSTYPE:-}" in
    msys*|cygwin*)
        script=$(cygpath -m -- "$script")
        export SWE_LOOP_BASH_EXE=$(cygpath -m -- "$(command -v bash)")
        task_idx=0
        if (( ${#args[@]} >= 1 )); then
            if [[ ${args[0]} == --timeout ]]; then
                task_idx=2
            elif [[ ${args[0]} == --timeout=* ]]; then
                task_idx=1
            fi
        fi
        agent_idx=$((task_idx + 2))
        if (( ${#args[@]} > task_idx )) && [[ -d ${args[task_idx]} ]]; then
            args[task_idx]=$(cygpath -m -- "${args[task_idx]}")
        fi
        if (( ${#args[@]} > agent_idx )) && [[ -e ${args[agent_idx]} ]]; then
            args[agent_idx]=$(cygpath -m -- "${args[agent_idx]}")
        fi
        ;;
    *)
        export SWE_LOOP_BASH_EXE=$(command -v bash)
        ;;
esac
exec "$py" -B "$script" "${args[@]}"
