#!/usr/bin/env bash
# Exercises launcher mechanics through loop.sh -> loop.py without a model or external services.
set -eu
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
base=$(mktemp -d)
trap 'rm -rf -- "$base"' EXIT
export CHECKOUT="$base/project with spaces"
export SHARED="$CHECKOUT/.swe-loop"
export TASK_NAME="task-a"
export TASK="$SHARED/$TASK_NAME"
mkdir -p "$TASK" "$base/elsewhere"
cp "$root/templates/"loop.{md,py,sh} "$SHARED/"
# Use a mock that checks working directory, env vars, argument boundaries and shared/local prompt.
cat > "$base/mock.sh" <<'MOCK'
set -eu
[[ "$PWD" -ef "$CHECKOUT" ]]
[[ $# == 3 && $1 == --model && $2 == 'model with spaces' ]]
[[ -n "${SWE_LOOP_TASK_DIR:-}" && -n "${SWE_LOOP_SHARED_DIR:-}" && -n "${SWE_LOOP_SESSION_STARTED:-}" ]]
for name in SWE_LOOP_BASH_EXE SWE_LOOP_BUDGET SWE_LOOP_CHECK_CMD SWE_LOOP_CHECK_TIMEOUT_S \
    SWE_LOOP_DEADLINE SWE_LOOP_DISABLE_HOOKS SWE_LOOP_EARLY_EXIT_WARN_S SWE_LOOP_ITER SWE_LOOP_ITER_TIMEOUT_S \
    SWE_LOOP_MAX_STALL SWE_LOOP_NOT_BEFORE SWE_LOOP_PS_ENGINE SWE_LOOP_RAW_ARGS SWE_LOOP_STOP_ON_CHECK_PASS; do
    [[ -z "${!name+x}" ]]
done
[[ "$3" == "Task workspace: "*$'\n'"Shared workspace: "*$'\n'* ]]
[[ "$3" == *'protocol marker'* ]]
if [[ "${MODE:-normal}" == check_stall ]]; then
    printf '%s\n' "$3" | sed -n '3p' >> "$TASK/seen-prompts.txt"
fi
printf '%s\n' "$$" >> "$TASK/calls"
case "${MODE:-normal}" in
    trace)
        [[ "$SWE_LOOP_ITER_SOFT_LIMIT_S" == 30 && "$SWE_LOOP_ALLOW_GIT_PUSH" == 1 ]]
        call=$(wc -l < "$TASK/calls")
        printf '%s' "$3" > "$TASK/prompt-$((call))" ;;
    check_pass) printf 'changed\n' > "$CHECKOUT/product.txt" ;;
    stop) printf 'Human decision needed\n' > "$TASK/STOP.md" ;;
    fail) exit 7 ;;
    stop_and_fail) printf 'Pause\n' > "$TASK/STOP.md"; exit 7 ;;
    timeout) sleep 15 ;;
    wait_for_deadline)
        while (( $(date +%s) < SWE_TEST_DEADLINE )); do sleep 0.2; done ;;
esac
MOCK
printf '\nshared protocol marker\n' >> "$SHARED/loop.md"
cat > "$base/mock-adapter" <<'MOCK'
#!/usr/bin/env bash
set -eu
[[ "$PWD" -ef "$CHECKOUT" ]]
{
    printf '%s\n' "${0##*/}"
    while (($# > 1)); do printf '%s\n' "$1"; shift; done
} > "$TASK/adapter-argv"
[[ $# == 1 && $1 == 'Task workspace: '*$'\n''Shared workspace: '*$'\n\n'*'shared protocol marker'* ]]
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
    "${launcher[@]}" "$TASK_NAME" 1 "$base/codex"
    diff -u <(printf '%s\n' codex exec) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-codex.sh" 'model with spaces' high -- --sandbox workspace-write
    diff -u <(printf '%s\n' team-codex.sh exec --model 'model with spaces' -c \
        model_reasoning_effort=high --sandbox workspace-write) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-claude.sh" sonnet medium
    diff -u <(printf '%s\n' team-claude.sh --model sonnet --effort medium -p) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-claude.sh" --yolo 'deepseek-flash[1m]' high
    diff -u <(printf '%s\n' team-claude.sh --dangerously-skip-permissions --model 'deepseek-flash[1m]' --effort high -p) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-codex.sh" --yolo
    diff -u <(printf '%s\n' team-codex.sh exec --yolo) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-copilot.sh" - xhigh -- --allow-tool=write
    diff -u <(printf '%s\n' team-copilot.sh --reasoning-effort xhigh --allow-tool=write -p) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/codex" exec --model legacy-model
    diff -u <(printf '%s\n' codex exec --model legacy-model) "$TASK/adapter-argv"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-claude.sh" --raw --print
    diff -u <(printf '%s\n' team-claude.sh --print) "$TASK/adapter-argv"
    rm "$TASK/adapter-argv"
    if "${launcher[@]}" "$TASK_NAME" 1 "$base/codex" model --effort high 2>/dev/null; then
        echo 'FAIL: invalid shorthand accepted' >&2; exit 1
    fi
    if "${launcher[@]}" "$TASK_NAME" 1 "$base/team-copilot.sh" --yolo 2>/dev/null; then
        echo 'FAIL: copilot --yolo accepted' >&2; exit 1
    fi
    [[ ! -e "$TASK/adapter-argv" ]]
    # Verify automatic Claude --settings wiring when hook.py is present
    cp "$root/templates/hook.py" "$SHARED/"
    "${launcher[@]}" "$TASK_NAME" 1 "$base/team-claude.sh" sonnet medium
    grep -Fxq -- '--settings' "$TASK/adapter-argv"
    rm "$SHARED/hook.py" "$TASK/adapter-argv"
}

check_launcher() {
    local name=$1; shift
    local -a launcher=("$@")
    unset MODE || true
    rm -f "$TASK/calls" "$TASK/STOP.md" "$TASK/ledger.jsonl" "$TASK/seen-prompts.txt"
    "${launcher[@]}" "$TASK_NAME" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 3 3 budget 0
    [[ $(wc -l < "$TASK/calls") -eq 3 ]]
    [[ $(sort -u "$TASK/calls" | wc -l) -eq 3 ]]
    [[ $(wc -l < "$TASK/ledger.jsonl") -eq 3 ]]
    echo "PASS $name: budget, fresh process, cwd, shared prompt, ledger, argv"
    "${launcher[@]}" "$TASK" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 budget 0
    [[ $(wc -l < "$TASK/calls") -eq 4 ]]
    touch "$TASK/STOP.md"
    "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 4 stop_file 0
    [[ $(wc -l < "$TASK/calls") -eq 4 ]]
    echo "PASS $name: pre-existing STOP prevents launch"
    rm "$TASK/STOP.md"
    MODE=stop "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 4 stop_file 0
    [[ $(wc -l < "$TASK/calls") -eq 5 && -f "$TASK/STOP.md" ]]
    echo "PASS $name: agent-created STOP prevents subsequent invocation"
    rm "$TASK/STOP.md"
    "${launcher[@]}" "$TASK_NAME" 2 bash "$base/mock.sh" --model 'model with spaces'
    [[ $(wc -l < "$TASK/calls") -eq 7 ]]
    echo "PASS $name: explicit restart after STOP removal"
    if MODE=fail "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"; then
        echo 'FAIL: child failure should stop the loop' >&2; exit 1
    fi
    check_report 1 4 backend_error 7
    [[ $(wc -l < "$TASK/calls") -eq 8 ]]
    echo "PASS $name: failed child does not launch another session"
    if "${launcher[@]}" "$TASK_NAME" 0 bash "$base/mock.sh" --model 'model with spaces' 2>/dev/null; then
        echo 'FAIL: invalid budget accepted' >&2; exit 1
    fi
    if "${launcher[@]}" nonexistent-task 1 bash "$base/mock.sh" --model 'model with spaces' 2>/dev/null; then
        echo 'FAIL: nonexistent task accepted' >&2; exit 1
    fi
    [[ $(wc -l < "$TASK/calls") -eq 8 ]]
    echo "PASS $name: reject zero budget and missing task"
    printf 'local override protocol marker\n' > "$TASK/loop.md"
    "${launcher[@]}" "$TASK_NAME" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 budget 0
    rm "$TASK/loop.md"
    echo "PASS $name: task-local loop.md override"
    mv "$SHARED/loop.md" "$SHARED/loop.saved"
    if "${launcher[@]}" "$TASK_NAME" 1 bash "$base/mock.sh" --model 'model with spaces' 2>/dev/null; then
        echo 'FAIL: missing protocol accepted' >&2; exit 1
    fi
    mv "$SHARED/loop.saved" "$SHARED/loop.md"
    [[ $(wc -l < "$TASK/calls") -eq 9 ]]
    echo "PASS $name: missing protocol does not invoke backend"
    MODE=stop "${launcher[@]}" "$TASK_NAME" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 stop_file 0
    echo "PASS $name: STOP on last call and batch reporting"
    rm -f "$TASK/calls" "$TASK/STOP.md"
    SWE_LOOP_NOT_BEFORE=9999999999 "${launcher[@]}" "$TASK_NAME" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 3 before_window 0
    SWE_LOOP_DEADLINE=1 "${launcher[@]}" "$TASK_NAME" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 0 3 window_closed 0
    if SWE_LOOP_NOT_BEFORE=2 SWE_LOOP_DEADLINE=2 "${launcher[@]}" "$TASK_NAME" 3 bash "$base/mock.sh" --model 'model with spaces' 2>/dev/null; then
        echo 'FAIL: invalid launch window accepted' >&2; exit 1
    fi
    [[ ! -e "$TASK/calls" ]]
    local deadline=$(( $(date +%s) + 8 ))
    MODE=wait_for_deadline SWE_LOOP_DEADLINE=$deadline SWE_TEST_DEADLINE=$deadline \
        "${launcher[@]}" "$TASK_NAME" 3 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 3 window_closed 0
    grep -Eq '^\[swe-loop\] invocation 1/3 started_epoch=[0-9]+$' "$base/report"
    [[ $(wc -l < "$TASK/calls") -eq 1 ]]
    echo "PASS $name: launch window checked again after a child returns"
    local code=0
    MODE=stop_and_fail "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report" || code=$?
    [[ "$code" -eq 7 && $(wc -l < "$TASK/calls") -eq 2 ]]
    check_report 1 4 backend_error 7
    grep -Fxq '[swe-loop] stop_file present_after_backend_error=true' "$base/report"
    rm "$TASK/STOP.md"
    echo "PASS $name: STOP and backend failure are both reported"
    code=0
    MODE=timeout SWE_LOOP_ITER_TIMEOUT_S=2 \
        "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report" || code=$?
    [[ "$code" -eq 124 ]]
    check_report 1 4 iter_timeout 124
    echo "PASS $name: per-iteration timeout"
    MODE=check_pass SWE_LOOP_EARLY_EXIT_WARN_S=300 SWE_LOOP_MAX_STALL=2 SWE_LOOP_ITER_TIMEOUT_S=60 \
        SWE_LOOP_CHECK_CMD='
            test -f product.txt || exit 6
            for name in SWE_LOOP_EARLY_EXIT_WARN_S SWE_LOOP_MAX_STALL SWE_LOOP_ITER_TIMEOUT_S \
                SWE_LOOP_CHECK_CMD SWE_LOOP_BASH_EXE SWE_LOOP_JOURNAL_DIR; do
                test -z "${!name+x}" || exit 7
            done
            test "$SWE_LOOP_ITER" -eq 1 && test -n "$SWE_LOOP_SESSION_STARTED" || exit 8
            echo "SWE_LOOP_METRIC=15/15"
        ' \
        "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 4 check_passed 0
    [[ $(grep -cF 'warning=short_session' "$base/report" || true) -eq 0 ]]
    grep -Fq 'check_passed' "$TASK/STOP.md"
    rm "$TASK/STOP.md"
    echo "PASS $name: a successful check suppresses the short-session warning"
    MODE=check_stall SWE_LOOP_EARLY_EXIT_WARN_S=300 \
        SWE_LOOP_CHECK_CMD='echo "SWE_LOOP_METRIC=13/15"; exit 1' SWE_LOOP_MAX_STALL=2 \
        "${launcher[@]}" "$TASK_NAME" 5 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 3 5 stalled 0
    [[ $(grep -c '^\[swe-loop\] warning=short_session ' "$base/report") -eq 3 ]]
    grep -Eq '^\[swe-loop\] warning=short_session invocation=1/5 exit=0 elapsed_s=[0-9]+ warn_below_s=300$' "$base/report"
    [[ $(grep -c '^\[swe-loop\] warning=repeated_check_failure ' "$base/report") -eq 2 ]]
    grep -Fxq '[swe-loop] warning=repeated_check_failure invocation=2/5 exit=1 metric=13/15' "$base/report"
    grep -Fq 'stalled' "$TASK/STOP.md"
    [[ -z $(sed -n '1p' "$TASK/seen-prompts.txt") ]]
    [[ $(sed -n '2p' "$TASK/seen-prompts.txt") == 'Check status: last_exit=1 metric=13/15' ]]
    [[ $(sed -n '3p' "$TASK/seen-prompts.txt") == 'Check status: last_exit=1 metric=13/15' ]]
    rm "$TASK/STOP.md"
    echo "PASS $name: stall breaker omits the previous batch's passing Check status"
    # Agent-written STOP.md still runs SWE_LOOP_CHECK_CMD and records verdict in ledger.jsonl
    MODE=stop SWE_LOOP_EARLY_EXIT_WARN_S=300 SWE_LOOP_CHECK_CMD='echo "SWE_LOOP_METRIC=3/6"; exit 1' \
        "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 4 stop_file 0
    [[ $(grep -cF 'warning=short_session' "$base/report" || true) -eq 0 ]]
    tail -n 1 "$TASK/ledger.jsonl" | grep -Fq '"check_exit": 1'
    tail -n 1 "$TASK/ledger.jsonl" | grep -Fq '"check_metric": "3/6"'
    grep -Fxq 'Human decision needed' "$TASK/STOP.md"
    rm "$TASK/STOP.md"
    echo "PASS $name: check verdict still recorded when agent writes STOP.md"

    MODE=check_stall SWE_LOOP_STOP_ON_CHECK_PASS=0 \
        SWE_LOOP_CHECK_CMD='echo "SWE_LOOP_METRIC=passing"; exit 0' \
        "${launcher[@]}" "$TASK_NAME" 2 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 2 2 budget 0
    [[ $(tail -n 2 "$TASK/seen-prompts.txt") == $'Check status: last_exit=1 metric=3/6\nCheck status: last_exit=0 metric=passing' ]]
    echo "PASS $name: restart restores the failed check and an in-batch pass replaces it"

    MODE=check_stall SWE_LOOP_MAX_STALL=1 SWE_LOOP_CHECK_CMD='
        if (( SWE_LOOP_ITER == 1 )); then
            echo "unverified=442"
        else
            echo "SWE_LOOP_METRIC=unverified=551"
        fi
        if (( SWE_LOOP_ITER == 3 )); then
            echo "SWE_LOOP_CHECK_SUMMARY=Product inventory still lacks evidence."
        else
            echo "SWE_LOOP_CHECK_SUMMARY=Full acceptance failed. Product coverage is incomplete."
        fi
        exit 1
    ' "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 3 4 stalled 0
    grep -Fxq '[swe-loop] check invocation=1/4 exit=1 metric=unverified=442' "$base/report"
    [[ $(grep -c '^\[swe-loop\] warning=repeated_check_failure ' "$base/report") -eq 1 ]]
    grep -Fxq '[swe-loop] warning=repeated_check_failure invocation=3/4 exit=1 metric=unverified=551' "$base/report"
    [[ $(tail -n 2 "$TASK/seen-prompts.txt" | sort -u) == 'Check status: last_exit=1 summary=Full acceptance failed. Product coverage is incomplete.' ]]
    tail -n 1 "$TASK/ledger.jsonl" | grep -Fq '"check_metric": "unverified=551"'
    tail -n 1 "$TASK/ledger.jsonl" | grep -Fq '"check_summary": "Product inventory still lacks evidence."'
    grep -Fq 'SWE_LOOP_METRIC=unverified=551' "$TASK/scratch/last-check.log"
    grep -Fq 'SWE_LOOP_CHECK_SUMMARY=Product inventory still lacks evidence.' "$TASK/scratch/last-check.log"
    rm "$TASK/STOP.md"
    MODE=check_stall SWE_LOOP_CHECK_CMD='exit 1' \
        "${launcher[@]}" "$TASK_NAME" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 budget 0
    [[ $(tail -n 1 "$TASK/seen-prompts.txt") == 'Check status: last_exit=1 summary=Product inventory still lacks evidence.' ]]
    echo "PASS $name: the prompt summary survives restart and the metric controls stalling"

    local limit call
    mkdir "$base/first-batch"
    for limit in 5 10; do
        rm -f "$TASK/calls" "$TASK/ledger.jsonl"
        MODE=trace SWE_LOOP_ITER=99 SWE_LOOP_BUDGET="$limit" \
            SWE_LOOP_ITER_SOFT_LIMIT_S=30 SWE_LOOP_ALLOW_GIT_PUSH=1 \
            SWE_LOOP_MAX_STALL=20 SWE_LOOP_ITER_TIMEOUT_S=60 SWE_LOOP_CHECK_TIMEOUT_S=30 \
            SWE_LOOP_NOT_BEFORE=1 SWE_LOOP_DEADLINE=9999999999 SWE_LOOP_DISABLE_HOOKS=1 \
            SWE_LOOP_STOP_ON_CHECK_PASS=1 \
            SWE_LOOP_CHECK_CMD='test -z "${SWE_LOOP_BUDGET+x}${SWE_LOOP_JOURNAL_DIR+x}" || exit 7; echo "SWE_LOOP_METRIC=checked-${SWE_LOOP_ITER:?}"; exit 1' \
            "${launcher[@]}" "$TASK_NAME" "$limit" bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
        check_report "$limit" "$limit" budget 0
        [[ $(wc -l < "$TASK/calls") -eq "$limit" ]]
        grep -Fq 'Check status: last_exit=1 metric=checked-4' "$TASK/prompt-5"
        grep -Fq '"invocation": 1,' "$TASK/ledger.jsonl"
        if grep -Eq '"(budget|stall)"' "$TASK/ledger.jsonl"; then
            echo 'FAIL: runner policy leaked into the ledger' >&2; exit 1
        fi
        for call in 1 2 3 4 5; do
            if [[ $limit == 5 ]]; then
                cp "$TASK/prompt-$call" "$base/first-batch/"
            else
                cmp "$base/first-batch/prompt-$call" "$TASK/prompt-$call"
            fi
        done
    done
    for limit in 5 10; do
        rm -f "$TASK/calls" "$TASK/ledger.jsonl"
        SWE_LOOP_CHECK_CMD='test "$SWE_LOOP_ITER" -eq 3' \
            "${launcher[@]}" "$TASK_NAME" "$limit" bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
        check_report 3 "$limit" check_passed 0
        rm "$TASK/STOP.md"
    done
    echo "PASS $name: budgets 5 and 10 give identical first five prompts and both stop on success at three"

    SWE_LOOP_EARLY_EXIT_WARN_S=300 SWE_LOOP_CHECK_CMD='printf "Controller paused\n" > "$SWE_LOOP_TASK_DIR/STOP.md"; exit 0' \
        "${launcher[@]}" "$TASK_NAME" 4 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 4 stop_file 0
    grep -Fxq 'Controller paused' "$TASK/STOP.md"
    tail -n 1 "$TASK/ledger.jsonl" | grep -Fq '"stop_file": true'
    [[ $(grep -cF 'warning=short_session' "$base/report" || true) -eq 0 ]]
    rm "$TASK/STOP.md"
    SWE_LOOP_EARLY_EXIT_WARN_S=300 SWE_LOOP_CHECK_CMD='' \
        "${launcher[@]}" "$TASK_NAME" 1 bash "$base/mock.sh" --model 'model with spaces' 2>"$base/report"
    check_report 1 1 budget 0
    grep -Fq 'warning=short_session' "$base/report"
    echo "PASS $name: STOP during a check is preserved and short unchecked sessions still warn"

    check_adapters "${launcher[@]}"
    echo "PASS $name: agent shorthand, prefixed commands, native args, copilot --yolo guard, and auto Claude hook wiring"
}
check_launcher Bash bash "$SHARED/loop.sh"
if [[ "$OSTYPE" == msys* || "$OSTYPE" == cygwin* ]]; then
    windows_shell=powershell.exe
    if ! command -v "$windows_shell" >/dev/null 2>&1; then windows_shell=pwsh; fi
    if command -v "$windows_shell" >/dev/null 2>&1; then
        rm -f -- "$TASK/STOP.md"
        cat > "$base/mock-native.ps1" <<'MOCK_NATIVE'
param([string] $Prompt)
$lines = $Prompt -split '\r?\n'
$workspace = $lines[0] -replace '^Task workspace: ', ''
$shared = $lines[1] -replace '^Shared workspace: ', ''
if ($workspace -notmatch '^[A-Za-z]:[/\\]' -or
    $shared -notmatch '^[A-Za-z]:[/\\]' -or
    !(Test-Path -LiteralPath (Join-Path $shared 'loop.md') -PathType Leaf)) {
    throw "Native backend cannot open workspace $workspace / $shared"
}
MOCK_NATIVE
        bash "$SHARED/loop.sh" "$TASK_NAME" 1 "$windows_shell" -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -m -- "$base/mock-native.ps1")" 2>"$base/report"
        check_report 1 1 budget 0
        echo 'PASS Bash: native backend can open the prompt workspace'
        printf '%s\n' '@echo off' 'set "SWE_TEST_BATCH_ARGS=%*"' \
            "$windows_shell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0mock-batch.ps1\"" > "$base/team-codex.cmd"
        cat > "$base/mock-batch.ps1" <<'MOCK_BATCH_NATIVE'
if ($env:SWE_TEST_BATCH_ARGS -cne 'exec -c model_reasoning_effort=high -') { exit 8 }
$promptText = [Console]::In.ReadToEnd()
if ($promptText -notlike 'Task workspace: *Shared workspace: *shared protocol marker*') { exit 9 }
MOCK_BATCH_NATIVE
        batch=$(cygpath -m -- "$base/team-codex.cmd")
        bash "$SHARED/loop.sh" "$TASK_NAME" 1 "$batch" - high 2>"$base/report"
        check_report 1 1 budget 0
        echo 'PASS Bash: Windows batch wrapper receives its prompt on stdin'
    fi
fi
