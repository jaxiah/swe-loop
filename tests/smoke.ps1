# No model calls. Use a fresh PowerShell process as the mock backend.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$shell = (Get-Process -Id $PID).Path
$root = Split-Path -Parent $PSScriptRoot
$base = Join-Path ([IO.Path]::GetTempPath()) ("swe-smoke-" + [guid]::NewGuid().ToString('N'))
$checkout = Join-Path $base 'project with spaces'
$task = Join-Path $checkout '.swe-loop/tasks/task-a'
$launcher = Join-Path $task 'loop.ps1'
$mock = Join-Path $base 'mock.ps1'
$stop = Join-Path $task 'STOP.md'
$calls = Join-Path $task 'calls'
function Test-Invocation([string]$Mode, [string]$Budget, [int]$Code, [int]$Total) {
    # Windows PowerShell wraps redirected native stderr in error records.
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -File $launcher $Budget $shell -NoProfile -File $mock $checkout $task $Mode --model 'model with spaces' 2>&1
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne $Code) { throw "Unexpected exit $LASTEXITCODE for $Mode. $output" }
    $report = switch ($Mode) {
        budget { '3/3 reason=budget' }
        preexisting { '0/4 reason=stop_file' }
        stop { "1/$Budget reason=stop_file" }
        failure { '1/4 reason=backend_error' }
        stop_and_fail { '1/4 reason=backend_error' }
        early { '0/4 reason=before_window' }
        expired { '0/4 reason=window_closed' }
    }
    if ($report -and "[swe-loop] batch used=$report" -notin [string[]]$output) {
        throw "Unexpected report for $Mode. $output"
    }
    if ($Mode -in 'budget','stop','failure','stop_and_fail' -and
        -not ($output -match "result invocation=1/$Budget exit=$Code elapsed_s=[0-9]+$")) {
        throw "Missing child result for $Mode"
    }
    if ($Mode -eq 'stop_and_fail' -and '[swe-loop] stop_file present_after_backend_error=true' -notin [string[]]$output) {
        throw 'Missing STOP observation'
    }
    if ($Mode -eq 'budget' -and -not ($output -match 'invocation 1/3 started_epoch=[0-9]+$')) {
        throw 'Missing invocation timestamp'
    }
    $ids = @(Get-Content -LiteralPath $calls)
    if ($ids.Count -ne $Total -or @($ids | Sort-Object -Unique).Count -ne $Total) {
        throw "Unexpected process count for $Mode"
    }
    Write-Output "PASS PowerShell $Mode"
}

function Test-Adapter([string]$Name, [string[]]$Options, [string[]]$Expected) {
    $mockPath = Join-Path $base $Name
    Copy-Item -LiteralPath "$base/adapter.ps1" -Destination $mockPath
    $result = & $launcher 1 $mockPath @Options
    if ($LASTEXITCODE -ne 0) { throw "Adapter failed for $Name" }
    $actual = ConvertFrom-Json -InputObject $result
    $promptText = "Task workspace: $task" + [char]10 + [char]10 + [IO.File]::ReadAllText("$task/loop.md")
    $want = @($Name) + $Expected + @($promptText)
    if ($actual.Count -ne $want.Count) { throw "Wrong argument count for $Name" }
    for ($i = 0; $i -lt $want.Count; $i++) {
        if ($actual[$i] -cne $want[$i]) { throw "Wrong argument $i for $Name" }
    }
}

function Test-BatchAdapter([string]$Name, [string[]]$Options, [string[]]$Expected) {
    $mockPath = Join-Path $base $Name
    $batch = @(
        '@echo off'
        'set "SWE_TEST_BATCH_ARGS=%*"'
        ('"{0}" -NoProfile -File "{1}" "%~nx0"' -f $shell, "$base/batch-adapter.ps1")
    ) -join [Environment]::NewLine
    [IO.File]::WriteAllText($mockPath, $batch)
    $result = & $launcher 1 $mockPath @Options
    if ($LASTEXITCODE -ne 0) { throw "Batch adapter failed for $Name" }
    $promptText = "Task workspace: $task" + [char]10 + [char]10 + [IO.File]::ReadAllText("$task/loop.md")
    $normalized = ($promptText -replace "\r\n", "`n").TrimEnd()
    $want = @($Name) + $Expected + @([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($normalized)))
    $actual = ConvertFrom-Json -InputObject $result
    if ($actual[-1] -cne $want[-1]) {
        $receivedPrompt = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($actual[-1]))
        $position = 0
        while ($position -lt [Math]::Min($receivedPrompt.Length, $normalized.Length) -and
               $receivedPrompt[$position] -ceq $normalized[$position]) { $position++ }
        $receivedCode = if ($position -lt $receivedPrompt.Length) { [int]$receivedPrompt[$position] }
        throw "Wrong stdin prompt for $Name at character $position (received code $receivedCode, length $($receivedPrompt.Length), expected $($normalized.Length))"
    }
    if ($result -cne (ConvertTo-Json -InputObject $want -Compress)) {
        $received = $actual | Select-Object -SkipLast 1
        throw "Wrong arguments for $Name (received $($received -join ' | '))"
    }
}

try {
    [IO.Directory]::CreateDirectory($task) | Out-Null
    Copy-Item -LiteralPath "$root/templates/loop.md","$root/templates/loop.ps1" -Destination $task
    [IO.File]::AppendAllText("$task/loop.md", "`nlocal protocol marker: `"quoted text`" $([char]0x6D4B)`n")
    $mockText = @'
$ErrorActionPreference = 'Stop'
$checkout, $task, $mode, $option, $model, $promptText = $args
if ($args.Count -ne 6 -or $PWD.Path -ne $checkout -or $option -ne '--model' -or $model -ne 'model with spaces') { exit 8 }
$expected = "Task workspace: $task" + [char]10 + [char]10 + [IO.File]::ReadAllText("$task/loop.md")
if ($promptText -cne $expected -or $promptText -notlike '*local protocol marker*') { exit 9 }
Add-Content -LiteralPath "$task/calls" -Value $PID
if ($mode -in 'stop','stop_and_fail') { Set-Content -LiteralPath "$task/STOP.md" -Value 'pause' }
if ($mode -in 'failure','stop_and_fail') { exit 7 }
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
    $savedStart = $env:SWE_LOOP_NOT_BEFORE
    $savedDeadline = $env:SWE_LOOP_DEADLINE
    try {
        $env:SWE_LOOP_NOT_BEFORE = '9999999999'
        $env:SWE_LOOP_DEADLINE = $null
        Test-Invocation early 4 0 8
        $env:SWE_LOOP_NOT_BEFORE = $null
        $env:SWE_LOOP_DEADLINE = '1'
        Test-Invocation expired 4 0 8
        $env:SWE_LOOP_NOT_BEFORE = '1'
        Test-Invocation invalid_window 4 2 8
    } finally {
        $env:SWE_LOOP_NOT_BEFORE = $savedStart
        $env:SWE_LOOP_DEADLINE = $savedDeadline
    }
    Test-Invocation stop_and_fail 4 7 9
    Remove-Item -LiteralPath $stop
    [IO.File]::WriteAllText("$base/adapter.ps1", @"
if (`$PSVersionTable.PSEdition -ne '$($PSVersionTable.PSEdition)') { exit 10 }
ConvertTo-Json -InputObject (@(`$MyInvocation.MyCommand.Name) + `$args) -Compress
"@)
    Test-Adapter 'team-codex.ps1' @('model with spaces','high','--','--sandbox','workspace-write') @(
        'exec','--model','model with spaces','-c','model_reasoning_effort=high','--sandbox','workspace-write')
    Test-Adapter 'team-claude.ps1' @('sonnet','medium') @('--model','sonnet','--effort','medium','-p')
    Test-Adapter 'team-claude.ps1' @('--yolo','deepseek-flash[1m]','high') @(
        '--dangerously-skip-permissions','--model','deepseek-flash[1m]','--effort','high','-p')
    Test-Adapter 'team-codex.ps1' @('--yolo') @('exec','--yolo')
    Test-Adapter 'team-copilot.ps1' @('-','xhigh') @('--reasoning-effort','xhigh','-p')
    Test-Adapter 'codex.ps1' @() @('exec')
    $nativeArgs = @('literal "quoted text" with trailing \', '', '-')
    Test-Adapter 'team-claude.ps1' (@('--raw') + $nativeArgs) $nativeArgs
    Write-Output 'PASS PowerShell agent shorthand and original command names'
    if ([IO.Path]::DirectorySeparatorChar -eq '\') {
        [IO.File]::WriteAllText("$base/batch-adapter.ps1", @'
$reader = [IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.UTF8Encoding]::new($false), $false)
$promptText = ($reader.ReadToEnd() -replace '\r\n', "`n").TrimEnd()
$encodedPrompt = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($promptText))
$forward = @([regex]::Matches($env:SWE_TEST_BATCH_ARGS, '"[^"]*"|[^\s"]+') | ForEach-Object { $_.Value.Trim('"') })
ConvertTo-Json -InputObject (@($args) + $forward + @($encodedPrompt)) -Compress
'@)
        Test-BatchAdapter 'team-codex.cmd' @('test model','high') @(
            'exec','--model','test model','-c','model_reasoning_effort=high','-')
        Test-BatchAdapter 'team-claude.cmd' @('sonnet','medium') @('--model','sonnet','--effort','medium','-p')
        Test-BatchAdapter 'team-copilot.bat' @('-','xhigh') @('--reasoning-effort','xhigh')
        Write-Output 'PASS PowerShell Windows batch wrappers receive their prompt on stdin'
    }
    Remove-Item -LiteralPath "$task/loop.md"
    Test-Invocation missing 1 1 9
} finally {
    if ((Split-Path -Parent $base) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $base) -match '^swe-smoke-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $base -Recurse -Force
    }
}
