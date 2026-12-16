# No model calls. Each mock backend is a new Nu process.
const root = path self ..
use ../templates/loop.nu backend-invocation

def check-adapters [] {
    let cases = [
        [codex [] [exec]]
        [team-codex ['model with spaces' high -- --sandbox workspace-write]
            [exec --model 'model with spaces' -c model_reasoning_effort=high --sandbox workspace-write]]
        ['C:\Program Files\dev-claude.cmd' [sonnet medium] [--model sonnet --effort medium -p]]
        [team-claude [--yolo 'deepseek-flash[1m]' high]
            [--dangerously-skip-permissions --model 'deepseek-flash[1m]' --effort high -p]]
        [team-codex [--yolo] [exec --yolo]]
        [team-copilot [- xhigh -- --allow-tool=write] [--reasoning-effort xhigh --allow-tool=write -p]]
        [codex [exec --model existing] [exec --model existing]]
        [claude [--raw --print] [--print]]
    ]
    for case in $cases {
        let actual = (backend-invocation $case.0 $case.1)
        if $actual.options != $case.2 or $actual.stdin {
            error make $"Unexpected backend arguments for ($case.0): ($actual)"
        }
    }
    let batch_cases = [
        [team-codex.cmd [gpt-test high] [exec --model gpt-test -c model_reasoning_effort=high '-']]
        [team-claude.cmd [sonnet medium] [--model sonnet --effort medium -p]]
        [team-copilot.bat [- xhigh] [--reasoning-effort xhigh]]
    ]
    for case in $batch_cases {
        let actual = (backend-invocation $case.0 $case.1 true)
        if $actual.options != $case.2 or not $actual.stdin {
            error make $"Unexpected batch wrapper arguments for ($case.0): ($actual)"
        }
    }
    if (backend-invocation claude.cmd [--raw -p] true) != {options: [-p], stdin: false} {
        error make 'Raw invocation should keep the prompt argument'
    }
    print 'PASS Nushell agent shorthand and native arguments'
}

def invoke [task: string, mode: string, budget: int, code: int, count: int] {
    let launcher = ($task | path join loop.nu)
    let mock = ($task | path join mock.nu)
    let result = (run-external -- $nu.current-exe -n $launcher $budget $nu.current-exe -n $mock $task $mode --model 'model with spaces' | complete)
    if $result.exit_code != $code { error make $"Unexpected exit for ($mode): ($result.exit_code) ($result.stderr)" }
    let report = match $mode {
        budget => '3/3 reason=budget'
        preexisting => '0/4 reason=stop_file'
        stop => $"1/($budget) reason=stop_file"
        failure => '1/4 reason=backend_error'
        stop_and_fail => '1/4 reason=backend_error'
        early => '0/4 reason=before_window'
        expired => '0/4 reason=window_closed'
        _ => ''
    }
    if $report != '' and $"[swe-loop] batch used=($report)" not-in ($result.stderr | lines) {
        error make $"Unexpected report for ($mode): ($result.stderr)"
    }
    if $mode in [budget stop failure stop_and_fail] and $"result invocation=1/($budget) exit=($code) elapsed_s=" not-in $result.stderr {
        error make $"Missing child result for ($mode)"
    }
    if $mode == stop_and_fail and '[swe-loop] stop_file present_after_backend_error=true' not-in ($result.stderr | lines) {
        error make 'Missing STOP observation'
    }
    if $mode == budget and $result.stderr !~ 'invocation 1/3 started_epoch=[0-9]+' {
        error make 'Missing invocation timestamp'
    }
    let calls = (open --raw ($task | path join calls) | lines)
    if ($calls | length) != $count or ($calls | uniq | length) != $count {
        error make $"Unexpected process count for ($mode)"
    }
    print $"PASS Nushell ($mode)"
}
def suite [base: string] {
    let task = ($base | path join 'project with spaces' .swe-loop tasks task-a)
    let stop = ($task | path join STOP.md)
    mkdir $task
    for name in [loop.nu loop.md] { cp ($root | path join templates $name) ($task | path join $name) }
    'local protocol marker' | save --append ($task | path join loop.md)
    r#'
def --wrapped main [task: string, mode: string, ...argv: string] {
    let expected = $"Task workspace: ($task)\n\n(open --raw ($task | path join loop.md))"
    if $env.PWD != ($task | path join .. .. .. | path expand) { exit 8 }
    if $argv != ['--model' 'model with spaces' $expected] or 'local protocol marker' not-in $expected { exit 9 }
    $"($nu.pid)\n" | save --append ($task | path join calls)
    if $mode in [stop stop_and_fail] { 'pause' | save ($task | path join STOP.md) }
    if $mode in [failure stop_and_fail] { exit 7 }
}
'# | save ($task | path join mock.nu)
    invoke $task budget 3 0 3
    'pause' | save $stop
    invoke $task preexisting 4 0 3
    rm --permanent $stop
    invoke $task stop 4 0 4
    rm --permanent $stop
    invoke $task restart 2 0 6
    invoke $task failure 4 7 7
    invoke $task invalid 0 1 7
    invoke $task stop 1 0 8
    rm --permanent $stop
    with-env {SWE_LOOP_NOT_BEFORE: '9999999999', SWE_LOOP_DEADLINE: ''} { invoke $task early 4 0 8 }
    with-env {SWE_LOOP_NOT_BEFORE: '', SWE_LOOP_DEADLINE: '1'} { invoke $task expired 4 0 8 }
    with-env {SWE_LOOP_NOT_BEFORE: '1', SWE_LOOP_DEADLINE: '1'} { invoke $task invalid_window 4 1 8 }
    invoke $task stop_and_fail 4 7 9
    rm --permanent $stop
    rm --permanent ($task | path join loop.md)
    invoke $task missing 1 1 9
}
check-adapters
let tmp = (mktemp -d)
try { suite $tmp } catch {|err|
    rm --permanent -r $tmp
    error make $err.msg
}
rm --permanent -r $tmp
