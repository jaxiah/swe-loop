# No model calls. Use a fresh PowerShell process as the mock backend.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$pwsh = (Get-Process -Id $PID).Path
$root = Split-Path -Parent $PSScriptRoot
$base = Join-Path ([IO.Path]::GetTempPath()) ("swe-smoke-" + [guid]::NewGuid().ToString('N'))
$checkout = Join-Path $base 'project with spaces'
$task = Join-Path $checkout '.swe-loop/tasks/task-a'
$launcher = Join-Path $task 'loop.ps1'
$mock = Join-Path $base 'mock.ps1'
$stop = Join-Path $task 'STOP.md'
$calls = Join-Path $task 'calls'
function Test-Invocation([string]$Mode, [string]$Budget, [int]$Code, [int]$Total) {
    $output = & $pwsh -NoProfile -File $launcher $Budget $pwsh -NoProfile -File $mock $checkout $task $Mode --model 'model with spaces' 2>&1
    if ($LASTEXITCODE -ne $Code) { throw "Unexpected exit $LASTEXITCODE for $Mode. $output" }
    $report = switch ($Mode) {
        budget { '3/3 reason=budget' }
        preexisting { '0/4 reason=stop_file' }
        stop { "1/$Budget reason=stop_file" }
        failure { '1/4 reason=backend_error' }
    }
    if ($report -and "[swe-loop] batch used=$report" -notin [string[]]$output) {
        throw "Unexpected report for $Mode. $output"
    }
    if ($Mode -in 'budget','stop','failure' -and
        -not ($output -match "result invocation=1/$Budget exit=$Code elapsed_s=[0-9]+$")) {
        throw "Missing child result for $Mode"
    }
    $ids = @(Get-Content -LiteralPath $calls)
    if ($ids.Count -ne $Total -or @($ids | Sort-Object -Unique).Count -ne $Total) {
        throw "Unexpected process count for $Mode"
    }
    Write-Output "PASS PowerShell $Mode"
}
try {
    [IO.Directory]::CreateDirectory($task) | Out-Null
    Copy-Item -LiteralPath "$root/templates/loop.md","$root/templates/loop.ps1" -Destination $task
    Add-Content -LiteralPath "$task/loop.md" -Value 'local protocol marker'
    $mockText = @'
$ErrorActionPreference = 'Stop'
$checkout, $task, $mode, $option, $model, $promptText = $args
if ($args.Count -ne 6 -or $PWD.Path -ne $checkout -or $option -ne '--model' -or $model -ne 'model with spaces') { exit 8 }
$expected = "Task workspace: $task" + [char]10 + [char]10 + [IO.File]::ReadAllText("$task/loop.md")
if ($promptText -cne $expected -or $promptText -notlike '*local protocol marker*') { exit 9 }
Add-Content -LiteralPath "$task/calls" -Value $PID
if ($mode -eq 'stop') { Set-Content -LiteralPath "$task/STOP.md" -Value 'pause' }
if ($mode -eq 'failure') { exit 7 }
'@
    [IO.File]::WriteAllText($mock, $mockText)
    Test-Invocation budget 3 0 3
    [IO.File]::WriteAllText($stop, 'pause')
    Test-Invocation preexisting 4 0 3
    Remove-Item -LiteralPath $stop
    Test-Invocation stop 4 0 4
    Remove-Item -LiteralPath $stop
    Test-Invocation restart 2 0 6
    Test-Invocation failure 4 7 7
    Test-Invocation invalid 0 2 7
    Test-Invocation stop 1 0 8
    Remove-Item -LiteralPath $stop
    Remove-Item -LiteralPath "$task/loop.md"
    Test-Invocation missing 1 1 8
} finally {
    if ((Split-Path -Parent $base) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $base) -match '^swe-smoke-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $base -Recurse -Force
    }
}
