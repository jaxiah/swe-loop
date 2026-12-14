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
Push-Location -LiteralPath (Join-Path $task '../../..')
try {
    for ($i = 1; $i -le $budget; $i++) {
        if (Test-Path -LiteralPath (Join-Path $task 'STOP.md')) { break }
        $promptText = "Task workspace: $task" + "`n`n" + [IO.File]::ReadAllText($protocol)
        [Console]::Error.WriteLine("[swe-loop] invocation $i/$budget")
        $command = Get-Command -Name $agent -CommandType Application,ExternalScript -ErrorAction Stop | Select-Object -First 1
        if ($command.CommandType -eq 'ExternalScript') {
            # npm may expose a .ps1 shim. Keep it outside the launcher's process.
            & pwsh -NoProfile -File $command.Source @backendArgs $promptText
        } else {
            & $command.Source @backendArgs $promptText
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} finally {
    Pop-Location
}
exit 0
