# No model calls. Use a fresh PowerShell process as the mock backend.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$shell = (Get-Process -Id $PID).Path
$root = Split-Path -Parent $PSScriptRoot
$base = Join-Path ([IO.Path]::GetTempPath()) ("swe-smoke-" + [guid]::NewGuid().ToString('N'))
$checkout = Join-Path $base 'project with spaces'
$shared = Join-Path $checkout '.swe-loop'
$taskName = 'task-a'
$task = Join-Path $shared $taskName
$launcher = Join-Path $shared 'loop.ps1'
$mock = Join-Path $base 'mock.ps1'
$stop = Join-Path $task 'STOP.md'
$calls = Join-Path $task 'calls'
$ledger = Join-Path $task 'ledger.jsonl'

function Test-Invocation([string]$Mode, [string]$Budget, [int]$Code, [int]$Total, [string]$TaskArg = $taskName, [string[]]$LeadArgs = @()) {
    # Windows PowerShell wraps redirected native stderr in error records.
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -File $launcher @LeadArgs $TaskArg $Budget $shell -NoProfile -File $mock $checkout $shared $task $Mode --model 'model with spaces' 2>&1
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne $Code) { throw "Unexpected exit $LASTEXITCODE for $Mode. $output" }
    $report = switch ($Mode) {
        budget { "$Budget/$Budget reason=budget" }
        preexisting { "0/$Budget reason=stop_file" }
        stop { "1/$Budget reason=stop_file" }
        failure { "1/$Budget reason=backend_error" }
        stop_and_fail { "1/$Budget reason=backend_error" }
        timeout { "$Budget/$Budget reason=iter_timeout" }
        trace { "$Budget/$Budget reason=budget" }
    }
    if ($report -and "[swe-loop] batch used=$report" -notin [string[]]$output) {
        throw "Unexpected report for $Mode. $output"
    }
    if ($Mode -in 'budget','stop','failure','stop_and_fail','timeout' -and
        -not ($output -match "result invocation=1/$Budget exit=$Code elapsed_s=[0-9]+$")) {
        throw "Missing child result for $Mode"
    }
    if ($Mode -eq 'stop_and_fail' -and '[swe-loop] stop_file present_after_backend_error=true' -notin [string[]]$output) {
        throw 'Missing STOP observation'
    }
    if ($Mode -eq 'budget' -and -not ($output -match "invocation 1/$Budget started_epoch=[0-9]+$")) {
        throw 'Missing invocation timestamp'
    }
    $ids = if (Test-Path -LiteralPath $calls) { @(Get-Content -LiteralPath $calls) } else { @() }
    $uniqueCount = @($ids | Sort-Object -Unique).Count
    if ($ids.Count -ne $Total -or $uniqueCount -ne $Total) {
        throw "Unexpected process count for $Mode (got $($ids.Count) calls, $uniqueCount distinct processes, want $Total)"
    }
    Write-Output "PASS PowerShell $Mode"
}

function Test-Adapter([string]$Name, [string[]]$Options, [string[]]$Expected) {
    $mockPath = Join-Path $base $Name
    Copy-Item -LiteralPath "$base/adapter.ps1" -Destination $mockPath
    $result = & $launcher $taskName 1 $mockPath @Options
    if ($LASTEXITCODE -ne 0) { throw "Adapter failed for $Name" }
    $actual = ConvertFrom-Json -InputObject $result
    $promptText = "Task workspace: $task`nShared workspace: $shared`n`n" + [IO.File]::ReadAllText("$shared/loop.md")
    $want = @($Name) + $Expected + @($promptText)
    if ($actual.Count -ne $want.Count) { throw "Wrong argument count for $Name (got $($actual.Count), want $($want.Count)): $result" }
    for ($i = 0; $i -lt $want.Count; $i++) {
        if ($actual[$i] -cne $want[$i]) { throw "Wrong argument $i for $Name (got '$($actual[$i])', want '$($want[$i])')" }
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
    $result = & $launcher $taskName 1 $mockPath @Options
    if ($LASTEXITCODE -ne 0) { throw "Batch adapter failed for $Name" }
    $promptText = "Task workspace: $task`nShared workspace: $shared`n`n" + [IO.File]::ReadAllText("$shared/loop.md")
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
    Copy-Item -LiteralPath "$root/templates/loop.md","$root/templates/loop.py","$root/templates/loop.ps1" -Destination $shared
    [IO.File]::AppendAllText("$shared/loop.md", "`nshared protocol marker: `"quoted text`" $([char]0x6D4B)`n", [Text.UTF8Encoding]::new($false))
    $mockText = @'
$ErrorActionPreference = 'Stop'
$checkout, $shared, $task, $mode, $option, $model, $promptText = $args
if ($args.Count -ne 7 -or $PWD.Path -ne $checkout -or $option -ne '--model' -or $model -ne 'model with spaces') { exit 8 }
if ($env:SWE_LOOP_TASK_DIR -ne $task -or $env:SWE_LOOP_SHARED_DIR -ne $shared -or !$env:SWE_LOOP_SESSION_STARTED) { exit 11 }
foreach ($name in 'SWE_LOOP_BASH_EXE','SWE_LOOP_BUDGET',
    'SWE_LOOP_ITER','SWE_LOOP_PS_ENGINE','SWE_LOOP_RAW_ARGS') {
    if (Test-Path -LiteralPath "Env:$name") { exit 12 }
}
$expectedHead = "Task workspace: $task`nShared workspace: $shared"
if (!$promptText.StartsWith($expectedHead)) { exit 9 }
if ($mode -eq 'trace') {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($promptText))
    [IO.File]::AppendAllText("$task/prompt-trace", $encoded + "`n")
}
if ($promptText -notlike '*protocol marker*') { exit 9 }
$startedAt = (Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks
Add-Content -LiteralPath "$task/calls" -Value "$PID/$startedAt"
if ($mode -eq 'timeout') { Start-Sleep -Seconds 15; exit 0 }
if ($mode -in 'stop','stop_and_fail') { Set-Content -LiteralPath "$task/STOP.md" -Value 'pause' }
if ($mode -in 'failure','stop_and_fail') { exit 7 }
'@
    [IO.File]::WriteAllText($mock, $mockText)

    Test-Invocation budget 3 0 3
    if (!(Test-Path -LiteralPath $ledger) -or @(Get-Content -LiteralPath $ledger).Count -ne 3) {
        throw 'Expected 3 ledger entries after budget run'
    }
    Test-Invocation restart 1 0 4 $task
    [IO.File]::WriteAllText($stop, 'pause')
    Test-Invocation preexisting 4 0 4
    Remove-Item -LiteralPath $stop
    Test-Invocation stop 4 0 5
    Remove-Item -LiteralPath $stop
    Test-Invocation restart 2 0 7
    Test-Invocation failure 4 7 8
    Test-Invocation invalid 0 2 8
    Test-Invocation missing_task 1 2 8 'nonexistent-task'
    Test-Invocation stop 1 0 9
    Remove-Item -LiteralPath $stop

    [IO.File]::WriteAllText("$task/loop.md", "local override protocol marker`n")
    Test-Invocation override 1 0 10
    Remove-Item -LiteralPath "$task/loop.md"

    Test-Invocation stop_and_fail 4 7 11
    Remove-Item -LiteralPath $stop

    Test-Invocation timeout 2 124 13 $taskName @('--timeout', '2')
    Test-Invocation invalid_timeout 4 2 13 $taskName @('--timeout', '0')

    $savedBudget = $env:SWE_LOOP_BUDGET
    $savedIter = $env:SWE_LOOP_ITER
    try {
        $env:SWE_LOOP_ITER = '99'
        $trace = Join-Path $task 'prompt-trace'
        foreach ($limit in 5,10) {
            Remove-Item -LiteralPath $calls,$ledger,$trace -ErrorAction SilentlyContinue
            $env:SWE_LOOP_BUDGET = "$limit"
            Test-Invocation trace $limit 0 $limit
            $prompts = @(Get-Content -LiteralPath $trace)
            if ($prompts.Count -ne $limit) {
                throw "Unexpected prompt trace count with budget $limit"
            }
            $prefix = $prompts[0..4] -join "`n"
            if ($limit -eq 5) {
                $reference = $prefix
            } elseif ($prefix -cne $reference) {
                throw 'First five prompts changed with the budget'
            }
            $ledgerText = Get-Content -LiteralPath $ledger -Raw
            if ($ledgerText -notmatch '"invocation": 1,' -or $ledgerText -match '"(budget|stall)"') {
                throw 'Unexpected ledger fields'
            }
        }
        Write-Output 'PASS PowerShell budgets 5 and 10 give identical first five prompts'
    } finally {
        $env:SWE_LOOP_ITER = $savedIter
        $env:SWE_LOOP_BUDGET = $savedBudget
    }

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
    Test-Adapter 'team-claude.ps1' @('--yolo','default','high') @('--dangerously-skip-permissions','--effort','high','-p')
    Test-Adapter 'team-copilot.ps1' @('-','xhigh') @('--reasoning-effort','xhigh','-p')
    Test-Adapter 'codex.ps1' @() @('exec')
    $nativeArgs = @('literal "quoted text" with trailing \', '', '-')
    Test-Adapter 'team-claude.ps1' (@('--raw') + $nativeArgs) $nativeArgs
    $ErrorActionPreference = 'Continue'
    & $shell -NoProfile -File $launcher $taskName 1 "$base/team-copilot.ps1" --yolo 2>$null | Out-Null
    $copilotYoloExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($copilotYoloExit -ne 2) { throw "Expected copilot --yolo exit 2, got $copilotYoloExit" }
    Write-Output 'PASS PowerShell agent shorthand, original command names, and copilot --yolo guard'

    # Auto-wiring Claude --settings when hook.py is beside loop.py
    Copy-Item -LiteralPath "$root/templates/hook.py" -Destination $shared
    $wiredOut = & $launcher $taskName 1 "$base/team-claude.ps1" sonnet medium
    $wiredArgs = ConvertFrom-Json -InputObject $wiredOut
    if ('--settings' -notin $wiredArgs) { throw "Expected automatic --settings wiring when hook.py is present: $wiredOut" }
    Remove-Item -LiteralPath "$shared/hook.py"
    Write-Output 'PASS PowerShell automatic Claude hook settings wiring'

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

    Remove-Item -LiteralPath "$shared/loop.md"
    Test-Invocation missing 1 1 10
} finally {
    if ((Split-Path -Parent $base) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $base) -match '^swe-smoke-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $base -Recurse -Force
    }
}
