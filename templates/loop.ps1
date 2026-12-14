# Usage: pwsh -NoProfile -File loop.ps1 N AGENT [ARG ...]
# Use raw arguments so backend switches cannot bind to launcher parameters.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$budget = 0
if ($args.Count -lt 2 -or $args[0] -notmatch '^[1-9][0-9]*$' -or
    ![int]::TryParse($args[0], [ref]$budget)) {
    [Console]::Error.WriteLine('Usage: loop.ps1 N AGENT [ARG ...]')
    exit 2
}
$task = $PSScriptRoot
$agent = $args[1]
$backendArgs = @($args | Select-Object -Skip 2)
$protocol = Join-Path $task 'loop.md'
$stop = Join-Path $task 'STOP.md'
Push-Location -LiteralPath (Join-Path $task '../../..')
try {
    for ($i = 1; $i -le $budget; $i++) {
        if (Test-Path -LiteralPath $stop) {
            [Console]::Error.WriteLine("[swe-loop] batch used=$($i-1)/$budget reason=stop_file")
            exit 0
        }
        $promptText = "Task workspace: $task" + "`n`n" + [IO.File]::ReadAllText($protocol)
        [Console]::Error.WriteLine("[swe-loop] invocation $i/$budget")
        $command = Get-Command -Name $agent -CommandType Application,ExternalScript -ErrorAction Stop | Select-Object -First 1
        $clock = [Diagnostics.Stopwatch]::StartNew()
        if ($command.CommandType -eq 'ExternalScript') {
            # npm may expose a .ps1 shim. Keep it outside the launcher's process.
            & pwsh -NoProfile -File $command.Source @backendArgs $promptText
        } else {
            & $command.Source @backendArgs $promptText
        }
        $code = $LASTEXITCODE
        $seconds = [Math]::Floor($clock.Elapsed.TotalSeconds)
        [Console]::Error.WriteLine("[swe-loop] result invocation=$i/$budget exit=$code elapsed_s=$seconds")
        if ($code -ne 0) {
            [Console]::Error.WriteLine("[swe-loop] batch used=$i/$budget reason=backend_error")
            exit $code
        }
    }
    $reason = if (Test-Path -LiteralPath $stop) { 'stop_file' } else { 'budget' }
    [Console]::Error.WriteLine("[swe-loop] batch used=$budget/$budget reason=$reason")
} finally {
    Pop-Location
}
exit 0
