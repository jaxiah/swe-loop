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
expected="$TASK"
if command -v cygpath >/dev/null; then
    if [[ "${RUNNER_NAME:-}" == Bash ]]; then
        expected=$(cygpath -m -- "$TASK")
    else
        expected=$(cygpath -w -- "$TASK")
    fi
fi
[[ "$3" == "Task workspace: $expected"$'\n\n'* ]]
[[ "$3" == *'local protocol marker'* ]]
printf '%s\n' "$$" >> "$TASK/calls"
case "${MODE:-normal}" in
    stop) printf 'Human decision needed\n' > "$TASK/STOP.md" ;;
    fail) exit 7 ;;
    stop_and_fail) printf 'Pause\n' > "$TASK/STOP.md"; exit 7 ;;
    wait_for_deadline)
        while (( $(date +%s) < SWE_LOOP_DEADLINE )); do sleep 0.2; done ;;
esac
MOCK
printf '\nlocal protocol marker\n' >> "$TASK/loop.md"
cat > "$base/mock-adapter" <<'MOCK'
#!/usr/bin/env bash
set -eu
[[ "$PWD" -ef "$CHECKOUT" ]]
{
    printf '%s\n' "${0##*/}"
    while (($# > 1)); do printf '%s\n' "$1"; shift; done
} > "$TASK/adapter-argv"
[[ $# == 1 && $1 == 'Task workspace: '*$'\n\n'*'local protocol marker'* ]]
MOCK
for name in codex team-codex.sh team-claude.sh team-copilot.sh; do
    cp "$base/mock-adapter" "$base/$name"
    chmod +x "$base/$name"
done
cd "$base/elsewhere"

check_report() {
    local used=$1 budget=$2 reason=$3 code=$4
    grep -Fxq "[swe-loop] batch used=$used/$budget reason=$reason" "$base/report"
    local count
    count=$(grep -Ec "^\[swe-loop\] result invocation=[0-9]+/$budget exit=$code elapsed_s=[0-9]+$" "$base/report" || true)
    [[ "$count" -eq "$used" ]]
}

check_adapters() {
    local -a launcher=("$@")
    rm -f "$TASK/STOP.md"
    "${launcher[@]}" 1 "$base/codex"
    diff -u <(printf '%s\n' codex exec) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-codex.sh" 'model with spaces' high -- --sandbox workspace-write
    diff -u <(printf '%s\n' team-codex.sh exec --model 'model with spaces' -c \
        model_reasoning_effort=high --sandbox workspace-write) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-claude.sh" sonnet medium
    diff -u <(printf '%s\n' team-claude.sh --model sonnet --effort medium -p) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-claude.sh" --yolo 'deepseek-flash[1m]' high
    diff -u <(printf '%s\n' team-claude.sh --dangerously-skip-permissions --model 'deepseek-flash[1m]' --effort high -p) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-codex.sh" --yolo
    diff -u <(printf '%s\n' team-codex.sh exec --yolo) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-copilot.sh" - xhigh -- --allow-tool=write
    diff -u <(printf '%s\n' team-copilot.sh --reasoning-effort xhigh --allow-tool=write -p) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/codex" exec --model legacy-model
    diff -u <(printf '%s\n' codex exec --model legacy-model) "$TASK/adapter-argv"
    "${launcher[@]}" 1 "$base/team-claude.sh" --raw --print
    diff -u <(printf '%s\n' team-claude.sh --print) "$TASK/adapter-argv"
    rm "$TASK/adapter-argv"
    if "${launcher[@]}" 1 "$base/codex" model --effort high; then
        echo 'FAIL: invalid shorthand accepted' >&2; exit 1
    fi
    [[ ! -e "$TASK/adapter-argv" ]]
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
    rm -f "$TASK/calls" "$TASK/STOP.md"
    SWE_LOOP_NOT_BEFORE=9999999999 "${launcher[@]}" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 3 before_window 0
    SWE_LOOP_DEADLINE=1 "${launcher[@]}" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 3 window_closed 0
    if SWE_LOOP_NOT_BEFORE=2 SWE_LOOP_DEADLINE=2 "${launcher[@]}" 3 bash "$base/mock.sh" --model 'model with spaces'; then
        echo 'FAIL: invalid launch window accepted' >&2; exit 1
    fi
    [[ ! -e "$TASK/calls" ]]
    MODE=wait_for_deadline SWE_LOOP_DEADLINE=$(( $(date +%s) + 8 )) \
        "${launcher[@]}" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 3 window_closed 0
    grep -Eq '^\[swe-loop\] invocation 1/3 started_epoch=[0-9]+$' "$base/report"
    [[ $(wc -l < "$TASK/calls") -eq 1 ]]
    echo "PASS $name: launch window checked again after a child returns"
    local code=0
    MODE=stop_and_fail "${launcher[@]}" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report" || code=$?
    [[ "$code" -eq 7 && $(wc -l < "$TASK/calls") -eq 2 ]]
    check_report 1 4 backend_error 7
    grep -Fxq '[swe-loop] stop_file present_after_backend_error=true' "$base/report"
    rm "$TASK/STOP.md"
    echo "PASS $name: STOP and backend failure are both reported"
    if [[ $name == Bash || ( "$OSTYPE" != msys* && "$OSTYPE" != cygwin* ) ]]; then
        check_adapters "${launcher[@]}"
        echo "PASS $name: agent shorthand, prefixed commands, and native arguments"
    fi
}
check_launcher Bash bash "$TASK/loop.sh"
if command -v nu >/dev/null 2>&1; then
    check_launcher Nushell nu --no-config-file "$TASK/loop.nu"
else
    echo 'SKIP Nushell: nu not installed'
fi
if command -v pwsh >/dev/null 2>&1; then
    check_launcher PowerShell pwsh -NoProfile -File "$TASK/loop.ps1"
    if [[ "$OSTYPE" == msys* || "$OSTYPE" == cygwin* ]]; then
        rm -f -- "$TASK/STOP.md"
        cat > "$base/mock-native.ps1" <<'MOCK_NATIVE'
param([string] $Prompt)
$workspace = ($Prompt -split '\r?\n', 2)[0] -replace '^Task workspace: ', ''
if (![IO.Path]::IsPathFullyQualified($workspace) -or
    !(Test-Path -LiteralPath (Join-Path $workspace 'loop.md') -PathType Leaf)) {
    throw "Native backend cannot open the task workspace $workspace"
}
MOCK_NATIVE
        bash "$TASK/loop.sh" 1 pwsh -NoProfile -File "$(cygpath -m -- "$base/mock-native.ps1")" 2>"$base/report"
        check_report 1 1 budget 0
        echo 'PASS Bash: native backend can open the prompt workspace'
        cat > "$base/team-codex.cmd" <<'MOCK_BATCH'
@echo off
pwsh -NoProfile -File "%~dp0mock-batch.ps1" %*
MOCK_BATCH
        cat > "$base/mock-batch.ps1" <<'MOCK_BATCH_NATIVE'
if (($args -join '|') -cne 'exec|-c|model_reasoning_effort=high|-') { exit 8 }
$promptText = [Console]::In.ReadToEnd()
if ($promptText -notlike 'Task workspace: *local protocol marker*') { exit 9 }
MOCK_BATCH_NATIVE
        batch=$(cygpath -m -- "$base/team-codex.cmd")
        bash "$TASK/loop.sh" 1 "$batch" - high 2>"$base/report"
        check_report 1 1 budget 0
        echo 'PASS Bash: Windows batch wrapper receives its prompt on stdin'
        if command -v nu >/dev/null 2>&1; then
            nu --no-config-file "$TASK/loop.nu" 1 "$batch" - high 2>"$base/report"
            check_report 1 1 budget 0
            echo 'PASS Nushell: Windows batch wrapper receives its prompt on stdin'
        fi
    fi
else
    echo 'SKIP PowerShell: pwsh not installed'
fi
