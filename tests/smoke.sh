#!/usr/bin/env bash
# Exercises only shell mechanics, without a model or external services.
set -eu
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
base=$(mktemp -d)
trap 'rm -rf -- "$base"' EXIT
export CHECKOUT="$base/project with spaces"
export TASK="$CHECKOUT/.swe-loop/tasks/task-a"
mkdir -p "$TASK" "$base/elsewhere"
cp "$root/templates/"loop.{md,sh,nu,ps1} "$TASK/"
# Use a mock that checks working directory, argument boundaries and local prompt.
cat > "$base/mock.sh" <<'MOCK'
set -eu
[[ "$PWD" -ef "$CHECKOUT" ]]
[[ $# == 3 && $1 == --model && $2 == 'model with spaces' ]]
# On Git Bash, Nu emits a native Windows path while MSYS converts the
# exported TASK to forward slashes. Compare equivalent spellings only.
expected="$TASK"
if [[ "${RUNNER_NAME:-}" != Bash ]] && command -v cygpath >/dev/null; then
    expected=$(cygpath -w "$TASK")
fi
[[ "$3" == "Task workspace: $expected"$'\n\n'* ]]
[[ "$3" == *'local protocol marker'* ]]
printf '%s\n' "$$" >> "$TASK/calls"
case "${MODE:-normal}" in
    stop) printf 'Human decision needed\n' > "$TASK/STOP.md" ;;
    fail) exit 7 ;;
esac
MOCK
printf '\nlocal protocol marker\n' >> "$TASK/loop.md"
cd "$base/elsewhere"

check_report() {
    local used=$1 budget=$2 reason=$3 code=$4
    grep -Fxq "[swe-loop] batch used=$used/$budget reason=$reason" "$base/report"
    local count
    count=$(grep -Ec "^\[swe-loop\] result invocation=[0-9]+/$budget exit=$code elapsed_s=[0-9]+$" "$base/report" || true)
    [[ "$count" -eq "$used" ]]
}

check_launcher() {
    local name=$1; shift
    export RUNNER_NAME="$name"
    local -a launcher=("$@")
    unset MODE || true
    rm -f "$TASK/calls" "$TASK/STOP.md"
    "${launcher[@]}" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 3 3 budget 0
    [[ $(wc -l < "$TASK/calls") -eq 3 ]]
    [[ $(sort -u "$TASK/calls" | wc -l) -eq 3 ]]
    echo "PASS $name: budget, fresh process, cwd, local prompt, argv"
    touch "$TASK/STOP.md"
    "${launcher[@]}" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 4 stop_file 0
    [[ $(wc -l < "$TASK/calls") -eq 3 ]]
    echo "PASS $name: pre-existing STOP prevents launch"
    rm "$TASK/STOP.md"
    MODE=stop "${launcher[@]}" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 4 stop_file 0
    [[ $(wc -l < "$TASK/calls") -eq 4 && -f "$TASK/STOP.md" ]]
    echo "PASS $name: agent-created STOP prevents subsequent invocation"
    rm "$TASK/STOP.md"
    "${launcher[@]}" 2 bash "$base/mock.sh" --model 'model with spaces'
    [[ $(wc -l < "$TASK/calls") -eq 6 ]]
    echo "PASS $name: explicit restart after STOP removal"
    if MODE=fail "${launcher[@]}" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"; then
        echo 'FAIL: child failure should stop the loop' >&2; exit 1
    fi
    check_report 1 4 backend_error 7
    [[ $(wc -l < "$TASK/calls") -eq 7 ]]
    echo "PASS $name: failed child does not launch another session"
    if "${launcher[@]}" 0 bash "$base/mock.sh" --model 'model with spaces'; then
        echo 'FAIL: invalid budget accepted' >&2; exit 1
    fi
    [[ $(wc -l < "$TASK/calls") -eq 7 ]]
    echo "PASS $name: reject zero budget"
    mv "$TASK/loop.md" "$TASK/loop.saved"
    if "${launcher[@]}" 1 bash "$base/mock.sh" --model 'model with spaces'; then
        echo 'FAIL: missing protocol accepted' >&2; exit 1
    fi
    mv "$TASK/loop.saved" "$TASK/loop.md"
    [[ $(wc -l < "$TASK/calls") -eq 7 ]]
    echo "PASS $name: missing protocol does not invoke backend"
    MODE=stop "${launcher[@]}" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 stop_file 0
    echo "PASS $name: STOP on last call and batch reporting"
}
check_launcher Bash bash "$TASK/loop.sh"
if command -v nu >/dev/null 2>&1; then
    check_launcher Nushell nu --no-config-file "$TASK/loop.nu"
else
    echo 'SKIP Nushell: nu not installed'
fi
if command -v pwsh >/dev/null 2>&1; then
    check_launcher PowerShell pwsh -NoProfile -File "$TASK/loop.ps1"
else
    echo 'SKIP PowerShell: pwsh not installed'
fi
