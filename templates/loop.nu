# Usage: nu loop.nu N AGENT [ARG ...] (prompt appended).
# Copy beside the task's loop.md before running.
const task = path self .
def --wrapped main [n: int, agent: string, ...args: string] {
    if $n <= 0 { error make {msg: "N must be positive"} }
    cd ($task | path join '..' '..' '..' | path expand)
    for i in 1..$n {
        if ($task | path join 'STOP.md' | path exists) { break }
        let protocol = (open --raw ($task | path join 'loop.md'))
        let prompt = $"Task workspace: ($task)\n\n($protocol)"
        print --stderr $"[swe-loop] invocation ($i)/($n)"
        run-external $agent ...$args $prompt
        if $env.LAST_EXIT_CODE != 0 { exit $env.LAST_EXIT_CODE }
    }
}
