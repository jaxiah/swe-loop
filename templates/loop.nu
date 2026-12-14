# Usage: nu loop.nu N AGENT [ARG ...] (prompt appended).
# Copy beside the task's loop.md before running.
const task = path self .
def --wrapped main [n: int, agent: string, ...args: string] {
    if $n <= 0 { error make {msg: "N must be positive"} }
    cd ($task | path join '..' '..' '..' | path expand)
    let stop = ($task | path join STOP.md)
    for i in 1..$n {
        if ($stop | path exists) {
            print --stderr $"[swe-loop] batch used=($i - 1)/($n) reason=stop_file"
            return
        }
        let protocol = (open --raw ($task | path join 'loop.md'))
        let prompt = $"Task workspace: ($task)\n\n($protocol)"
        print --stderr $"[swe-loop] invocation ($i)/($n)"
        let start = (date now)
        # Keep stdout streaming. In scripts Nu throws on a nonzero child exit.
        let code = try {
            run-external -- $agent ...$args $prompt
            0
        } catch {|err|
            if $err.exit_code? == null { error make {msg: $err.msg} }
            $err.exit_code
        }
        let seconds = (((date now) - $start) // 1sec)
        print --stderr $"[swe-loop] result invocation=($i)/($n) exit=($code) elapsed_s=($seconds)"
        if $code != 0 {
            print --stderr $"[swe-loop] batch used=($i)/($n) reason=backend_error"
            exit $code
        }
    }
    let reason = if ($stop | path exists) { 'stop_file' } else { 'budget' }
    print --stderr $"[swe-loop] batch used=($n)/($n) reason=($reason)"
}
