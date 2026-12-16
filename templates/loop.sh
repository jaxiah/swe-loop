#!/usr/bin/env bash
# Copy beside the task's loop.md before running.
set -eu
usage() {
    echo 'Usage: bash loop.sh N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]' >&2
    echo '       bash loop.sh N AGENT --raw ARG ...' >&2
    exit 2
}
if [[ $# -lt 2 || ! $1 =~ ^[1-9][0-9]*$ ]]; then
    usage
fi
n=$1
agent=$2
shift 2
not_before=${SWE_LOOP_NOT_BEFORE:-}
deadline=${SWE_LOOP_DEADLINE:-}
if [[ -n $not_before && ! $not_before =~ ^[1-9][0-9]{0,9}$ ]] ||
   [[ -n $deadline && ! $deadline =~ ^[1-9][0-9]{0,9}$ ]] ||
   { [[ -n $not_before && -n $deadline ]] && ((not_before >= deadline)); }; then
    echo '[swe-loop] invalid launch window: use ordered positive Unix seconds' >&2
    exit 2
fi

task=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
prompt_task=$task
case "$OSTYPE" in
    msys*|cygwin*) prompt_task=$(cygpath -m -- "$task") ;;
esac
cd -- "$task/../../.." # <checkout>/.swe-loop/tasks/<task>

# Inspect the name for dispatch and keep the original executable in argv.
name=${agent//\\//}
name=$(printf '%s' "${name##*/}" | tr '[:upper:]' '[:lower:]')
case "$name" in
    *.exe|*.cmd|*.bat|*.ps1|*.com|*.sh|*.nu) name=${name%.*} ;;
esac
family=
case "$name" in
    codex|*-codex)     family=codex ;;
    claude|*-claude)   family=claude ;;
    copilot|*-copilot) family=copilot ;;
esac

argv=("$agent" "$@")
prompt_via_stdin=false
first=${1-}
yolo=
if [[ $first == --yolo ]]; then
    case "$family" in
        codex)  yolo=--yolo ;;
        claude) yolo=--dangerously-skip-permissions ;;
    esac
    if [[ -n $yolo ]]; then
        shift
        first=${1-}
        [[ $first == -- || $first == - || $first != -* ]] || usage
        [[ $family != codex || ( $first != exec && $first != e ) ]] || usage
    fi
fi
if [[ -n $family && $first == --raw ]]; then
    shift
    argv=("$agent" "$@")
elif [[ -n $family && ( $first != -* || $first == - || $first == -- ) ]] &&
     [[ $family != codex || ( $first != exec && $first != e ) ]]; then
    model=
    effort=
    if [[ $# -gt 0 && $1 != -- ]]; then model=$1; shift; fi
    if [[ $# -gt 0 && $1 != -- ]]; then effort=$1; shift; fi
    if [[ $# -gt 0 ]]; then
        [[ $1 == -- ]] || usage
        shift
    fi
    if [[ -n $effort && ! $effort =~ ^[a-z][a-z0-9_-]*$ ]]; then
        usage
    fi
    case "$OSTYPE" in
        msys*|cygwin*)
            resolved=$(command -v -- "$agent" || printf '%s' "$agent")
            case "$(printf '%s' "$resolved" | tr '[:upper:]' '[:lower:]')" in
                *.cmd|*.bat) prompt_via_stdin=true ;;
            esac
            ;;
    esac
    argv=("$agent")
    if [[ $family == codex ]]; then argv+=(exec); fi
    if [[ -n $yolo ]]; then argv+=("$yolo"); fi
    if [[ -n $model && $model != - ]]; then argv+=(--model "$model"); fi
    if [[ -n $effort ]]; then
        case "$family" in
            codex)   argv+=(-c "model_reasoning_effort=$effort") ;;
            claude)  argv+=(--effort "$effort") ;;
            copilot) argv+=(--reasoning-effort "$effort") ;;
        esac
    fi
    argv+=("$@")
    case "$family:$prompt_via_stdin" in
        codex:true) argv+=(-) ;;
        claude:*|copilot:false) argv+=(-p) ;;
    esac
fi

for ((i=1; i<=n; i++)); do
    if [[ -e "$task/STOP.md" ]]; then
        printf '[swe-loop] batch used=%s/%s reason=stop_file\n' "$((i-1))" "$n" >&2
        exit 0
    fi
    prompt=$(printf 'Task workspace: %s\n\n' "$prompt_task"; cat -- "$task/loop.md")
    now=$(date +%s)
    reason=
    if [[ -n $not_before ]] && ((now < not_before)); then
        reason=before_window
    elif [[ -n $deadline ]] && ((now >= deadline)); then
        reason=window_closed
    fi
    if [[ -n $reason ]]; then
        printf '[swe-loop] batch used=%s/%s reason=%s\n' "$((i-1))" "$n" "$reason" >&2
        exit 0
    fi
    printf '[swe-loop] invocation %s/%s started_epoch=%s\n' "$i" "$n" "$now" >&2
    start=$SECONDS
    code=0
    if [[ $prompt_via_stdin == true ]]; then
        printf '%s' "$prompt" | "${argv[@]}" || code=$?
    else
        "${argv[@]}" "$prompt" || code=$?
    fi
    printf '[swe-loop] result invocation=%s/%s exit=%s elapsed_s=%s\n' "$i" "$n" "$code" "$((SECONDS-start))" >&2
    if ((code != 0)); then
        if [[ -e "$task/STOP.md" ]]; then
            printf '[swe-loop] stop_file present_after_backend_error=true\n' >&2
        fi
        printf '[swe-loop] batch used=%s/%s reason=backend_error\n' "$i" "$n" >&2
        exit "$code"
    fi
done
reason=budget
if [[ -e "$task/STOP.md" ]]; then reason=stop_file; fi
printf '[swe-loop] batch used=%s/%s reason=%s\n' "$n" "$n" "$reason" >&2
