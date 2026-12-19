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
        if (( ${#args[@]} >= 1 )) && [[ -d ${args[0]} ]]; then
            args[0]=$(cygpath -m -- "${args[0]}")
        fi
        if (( ${#args[@]} >= 3 )) && [[ -e ${args[2]} ]]; then
            args[2]=$(cygpath -m -- "${args[2]}")
        fi
        ;;
    *)
        export SWE_LOOP_BASH_EXE=$(command -v bash)
        ;;
esac
exec "$py" -B "$script" "${args[@]}"
