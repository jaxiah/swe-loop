# Usage: nu loop.nu N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]
# Copy beside the task's loop.md before running.
const task = path self .

export def backend-invocation [agent: string, args: list<string>, batch: bool = false] {
    # Resolve options by family and launch the original command.
    let name = ($agent | str replace --all '\' '/' | path basename | str lowercase
        | str replace --regex '\.(exe|cmd|bat|ps1|com|sh|nu)$' '')
    let family = ($name | parse --regex '(^|-)(?<family>codex|claude|copilot)$'
        | get --optional 0.family | default '')
    if $family == '' { return {options: $args, stdin: false} }
    let yolo = if ($args | get --optional 0) == '--yolo' {
        match $family { codex => [--yolo], claude => [--dangerously-skip-permissions], _ => [] }
    } else { [] }
    let args = ($args | skip ($yolo | length))
    let first = ($args | get --optional 0 | default '')
    let explicit = (($family == codex and $first in [exec e]) or
        ($first not-in ['-' '--'] and ($first | str starts-with '-')))
    if $explicit {
        if ($yolo | is-not-empty) {
            error make {msg: 'Use --yolo with launcher shorthand or pass native options with --raw'}
        }
        if $first == '--raw' { return {options: ($args | skip 1), stdin: false} }
        return {options: $args, stdin: false}
    }

    let separator = ($args | enumerate | where item == '--' | get --optional 0.index
        | default ($args | length))
    let selection = ($args | take $separator)
    let model = ($selection | get --optional 0 | default '-')
    let effort = ($selection | get --optional 1 | default '')
    if $separator > 2 or ($effort != '' and $effort !~ '^[a-z][a-z0-9_-]*$') {
        error make {msg: 'Usage: nu loop.nu N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]'}
    }
    let extra = ($args | skip ($separator + 1))
    let model_args = if $model not-in ['', '-'] { [--model $model] } else { [] }
    let effort_args = if $effort == '' { [] } else {
        match $family {
            codex => [-c $"model_reasoning_effort=($effort)"]
            claude => [--effort $effort]
            copilot => [--reasoning-effort $effort]
        }
    }
    let start = if $family == codex { [exec] } else { [] }
    let end = match [$family $batch] {
        [codex true] => ['-']
        [codex false] | [copilot true] => []
        _ => [-p]
    }
    {options: [...$start ...$yolo ...$model_args ...$effort_args ...$extra ...$end], stdin: $batch}
}

def --wrapped main [n: int, agent: string, ...args: string] {
    if $n <= 0 { error make {msg: "N must be positive"} }
    let bounds = ([$env.SWE_LOOP_NOT_BEFORE? $env.SWE_LOOP_DEADLINE?] | each {|entry|
        let value = ($entry | default '' | into string)
        if $value == '' { 0 } else {
            if $value !~ '^[1-9][0-9]{0,9}\z' {
                error make {msg: '[swe-loop] invalid launch window: use ordered positive Unix seconds'}
            }
            $value | into int
        }
    })
    let not_before = $bounds.0
    let deadline = $bounds.1
    if $deadline > 0 and $not_before >= $deadline {
        error make {msg: '[swe-loop] invalid launch window: use ordered positive Unix seconds'}
    }
    cd ($task | path join '..' '..' '..' | path expand)
    # Windows batch wrappers cannot safely forward a multiline argument.
    let batch = if $nu.os-info.name == windows {
        (which --all $agent | where type == external | get --optional 0.path | default $agent
            | str lowercase) =~ '\.(cmd|bat)$'
    } else {
        false
    }
    let invocation = (backend-invocation $agent $args $batch)
    let stop = ($task | path join STOP.md)
    for i in 1..$n {
        if ($stop | path exists) {
            print --stderr $"[swe-loop] batch used=($i - 1)/($n) reason=stop_file"
            return
        }
        let protocol = (open --raw ($task | path join 'loop.md'))
        let prompt = $"Task workspace: ($task)\n\n($protocol)"
        let start = (date now)
        let now = (($start | into int) // 1000000000)
        let reason = if $now < $not_before { 'before_window' } else if $deadline > 0 and $now >= $deadline { 'window_closed' } else { '' }
        if $reason != '' {
            print --stderr $"[swe-loop] batch used=($i - 1)/($n) reason=($reason)"
            return
        }
        print --stderr $"[swe-loop] invocation ($i)/($n) started_epoch=($now)"
        # Keep stdout streaming. In scripts Nu throws on a nonzero child exit.
        let code = try {
            if $invocation.stdin {
                $prompt | run-external -- $agent ...$invocation.options
            } else {
                run-external -- $agent ...$invocation.options $prompt
            }
            0
        } catch {|err|
            if $err.exit_code? == null { error make {msg: $err.msg} }
            $err.exit_code
        }
        let seconds = (((date now) - $start) // 1sec)
        print --stderr $"[swe-loop] result invocation=($i)/($n) exit=($code) elapsed_s=($seconds)"
        if $code != 0 {
            if ($stop | path exists) {
                print --stderr '[swe-loop] stop_file present_after_backend_error=true'
            }
            print --stderr $"[swe-loop] batch used=($i)/($n) reason=backend_error"
            exit $code
        }
    }
    let reason = if ($stop | path exists) { 'stop_file' } else { 'budget' }
    print --stderr $"[swe-loop] batch used=($n)/($n) reason=($reason)"
}
