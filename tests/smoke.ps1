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

function Test-Invocation([string]$Mode, [string]$Budget, [int]$Code, [int]$Total, [string]$TaskArg = $taskName) {
    # Windows PowerShell wraps redirected native stderr in error records.
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -File $launcher $TaskArg $Budget $shell -NoProfile -File $mock $checkout $shared $task $Mode --model 'model with spaces' 2>&1
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne $Code) { throw "Unexpected exit $LASTEXITCODE for $Mode. $output" }
    $report = switch ($Mode) {
        budget { "$Budget/$Budget reason=budget" }
        preexisting { "0/$Budget reason=stop_file" }
        stop { "1/$Budget reason=stop_file" }
        failure { "1/$Budget reason=backend_error" }
        stop_and_fail { "1/$Budget reason=backend_error" }
        early { "0/$Budget reason=before_window" }
        expired { "0/$Budget reason=window_closed" }
        timeout { "1/$Budget reason=iter_timeout" }
        check_pass { "1/$Budget reason=check_passed" }
        check_stall { "3/$Budget reason=stalled" }
        check_summary { "3/$Budget reason=stalled" }
        check_stop { "1/$Budget reason=stop_file" }
        check_resume { "$Budget/$Budget reason=budget" }
        short_unchecked { "$Budget/$Budget reason=budget" }
        trace { "$Budget/$Budget reason=budget" }
        trace_early { "3/$Budget reason=check_passed" }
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
    if ($Mode -in 'check_pass','stop','check_stop' -and ($output -match '^\[swe-loop\] warning=short_session ')) {
        throw "Unexpected short-session warning for $Mode"
    }
    if ($Mode -eq 'short_unchecked' -and -not ($output -match '^\[swe-loop\] warning=short_session ')) {
        throw 'Expected short-session warning when no check is configured'
    }
    if ($Mode -eq 'check_stall') {
        if (@($output -match '^\[swe-loop\] warning=short_session .* warn_below_s=300$').Count -ne 3) {
            throw 'Expected one short-session warning per failed check'
        }
        if (@($output -match '^\[swe-loop\] warning=repeated_check_failure ').Count -ne 2) {
            throw 'Expected one warning per repeated failure, including the failure that pauses the batch'
        }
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
foreach ($name in 'SWE_LOOP_BASH_EXE','SWE_LOOP_BUDGET','SWE_LOOP_CHECK_CMD','SWE_LOOP_CHECK_TIMEOUT_S',
    'SWE_LOOP_DEADLINE','SWE_LOOP_DISABLE_HOOKS','SWE_LOOP_EARLY_EXIT_WARN_S','SWE_LOOP_ITER','SWE_LOOP_ITER_TIMEOUT_S',
    'SWE_LOOP_MAX_STALL','SWE_LOOP_NOT_BEFORE','SWE_LOOP_PS_ENGINE','SWE_LOOP_RAW_ARGS','SWE_LOOP_STOP_ON_CHECK_PASS') {
    if (Test-Path -LiteralPath "Env:$name") { exit 12 }
}
$expectedHead = "Task workspace: $task`nShared workspace: $shared"
if (!$promptText.StartsWith($expectedHead)) { exit 9 }
if ($mode -in 'check_stall','check_resume','check_summary') {
    [IO.File]::AppendAllText("$task/seen-prompts.txt", ($promptText -split "`n")[2] + "`n")
}
if ($mode -eq 'trace') {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($promptText))
    [IO.File]::AppendAllText("$task/prompt-trace", $encoded + "`n")
}
if ($promptText -notlike '*protocol marker*') { exit 9 }
$startedAt = (Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks
Add-Content -LiteralPath "$task/calls" -Value "$PID/$startedAt"
if ($mode -eq 'check_pass') { Set-Content -LiteralPath "$checkout/product.txt" -Value 'changed' }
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

    $savedStart = $env:SWE_LOOP_NOT_BEFORE
    $savedDeadline = $env:SWE_LOOP_DEADLINE
    try {
        $env:SWE_LOOP_NOT_BEFORE = '9999999999'
        $env:SWE_LOOP_DEADLINE = $null
        Test-Invocation early 4 0 10
        $env:SWE_LOOP_NOT_BEFORE = $null
        $env:SWE_LOOP_DEADLINE = '1'
        Test-Invocation expired 4 0 10
        $env:SWE_LOOP_NOT_BEFORE = '1'
        Test-Invocation invalid_window 4 2 10
    } finally {
        $env:SWE_LOOP_NOT_BEFORE = $savedStart
        $env:SWE_LOOP_DEADLINE = $savedDeadline
    }

    Test-Invocation stop_and_fail 4 7 11
    Remove-Item -LiteralPath $stop

    $savedTimeout = $env:SWE_LOOP_ITER_TIMEOUT_S
    try {
        $env:SWE_LOOP_ITER_TIMEOUT_S = '2'
        Test-Invocation timeout 4 124 12
    } finally {
        $env:SWE_LOOP_ITER_TIMEOUT_S = $savedTimeout
    }

    $savedCheck = $env:SWE_LOOP_CHECK_CMD
    $savedStall = $env:SWE_LOOP_MAX_STALL
    $savedEarlyExitWarn = $env:SWE_LOOP_EARLY_EXIT_WARN_S
    try {
        $env:SWE_LOOP_CHECK_CMD = @'
if (!(Test-Path -LiteralPath product.txt)) { exit 6 }
foreach ($name in 'SWE_LOOP_EARLY_EXIT_WARN_S','SWE_LOOP_MAX_STALL','SWE_LOOP_ITER_TIMEOUT_S',
    'SWE_LOOP_CHECK_CMD','SWE_LOOP_PS_ENGINE','SWE_LOOP_JOURNAL_DIR') {
    if (Test-Path -LiteralPath "Env:$name") { exit 7 }
}
if ($env:SWE_LOOP_ITER -ne '1' -or !$env:SWE_LOOP_SESSION_STARTED) { exit 8 }
Write-Output "SWE_LOOP_METRIC=15/15"
'@
        $env:SWE_LOOP_MAX_STALL = '2'
        $env:SWE_LOOP_ITER_TIMEOUT_S = '60'
        $env:SWE_LOOP_EARLY_EXIT_WARN_S = '300'
        Test-Invocation check_pass 4 0 13
        if (!(Test-Path -LiteralPath $stop) -or (Get-Content -LiteralPath $stop -Raw) -notlike '*check_passed*') {
            throw 'Expected check_passed STOP.md'
        }
        Remove-Item -LiteralPath $stop

        $env:SWE_LOOP_CHECK_CMD = 'Write-Output "SWE_LOOP_METRIC=13/15"; exit 1'
        $env:SWE_LOOP_MAX_STALL = '2'
        Test-Invocation check_stall 5 0 16
        if (!(Test-Path -LiteralPath $stop) -or (Get-Content -LiteralPath $stop -Raw) -notlike '*stalled*') {
            throw 'Expected stalled STOP.md'
        }
        $seen = @(Get-Content -LiteralPath "$task/seen-prompts.txt")
        if (![string]::IsNullOrEmpty($seen[0]) -or
            $seen[1] -cne 'Check status: last_exit=1 metric=13/15' -or
            $seen[2] -cne 'Check status: last_exit=1 metric=13/15') {
            throw "Unexpected Check status header: $($seen -join ' | ')"
        }
        Remove-Item -LiteralPath $stop

        # Agent-written STOP.md still triggers SWE_LOOP_CHECK_CMD and records verdict in ledger.jsonl
        $env:SWE_LOOP_CHECK_CMD = 'Write-Output "SWE_LOOP_METRIC=3/6"; exit 1'
        $env:SWE_LOOP_MAX_STALL = $null
        Test-Invocation stop 4 0 17
        $lastLedger = (Get-Content -LiteralPath $ledger | Select-Object -Last 1) | ConvertFrom-Json
        if (!$lastLedger.stop_file -or $lastLedger.check_exit -ne 1 -or $lastLedger.check_metric -cne '3/6') {
            throw "Expected check verdict recorded alongside agent STOP.md: $lastLedger"
        }
        if ((Get-Content -LiteralPath $stop -Raw).Trim() -cne 'pause') {
            throw 'Agent STOP.md should not be overwritten by check'
        }
        Remove-Item -LiteralPath $stop

        Test-Invocation check_resume 1 0 18
        $lastSeen = Get-Content -LiteralPath "$task/seen-prompts.txt" -Tail 1
        if ($lastSeen -cne 'Check status: last_exit=1 metric=3/6') {
            throw "Expected previous failed check on restart, received '$lastSeen'"
        }

        $env:SWE_LOOP_CHECK_CMD = 'Set-Content -LiteralPath (Join-Path $env:SWE_LOOP_TASK_DIR "STOP.md") -Value "Controller paused"; exit 0'
        Test-Invocation check_stop 4 0 19
        if ((Get-Content -LiteralPath $stop -Raw).Trim() -cne 'Controller paused') {
            throw 'Expected STOP.md written during the check to be preserved'
        }
        Remove-Item -LiteralPath $stop

        $env:SWE_LOOP_MAX_STALL = '1'
        $env:SWE_LOOP_CHECK_CMD = @'
if ($env:SWE_LOOP_ITER -eq '1') {
    Write-Output 'unverified=442'
} else {
    Write-Output 'SWE_LOOP_METRIC=unverified=551'
}
if ($env:SWE_LOOP_ITER -eq '3') {
    Write-Output 'SWE_LOOP_CHECK_SUMMARY=Product inventory still lacks evidence.'
} else {
    Write-Output 'SWE_LOOP_CHECK_SUMMARY=Full acceptance failed. Product coverage is incomplete.'
}
exit 1
'@
        Test-Invocation check_summary 4 0 22
        $seen = @(Get-Content -LiteralPath "$task/seen-prompts.txt" -Tail 2)
        $expected = 'Check status: last_exit=1 summary=Full acceptance failed. Product coverage is incomplete.'
        if ($seen.Count -ne 2 -or $seen[0] -cne $expected -or $seen[1] -cne $expected) {
            throw "Unexpected Check status during summary test: $($seen -join ' | ')"
        }
        $checkEntries = @(Get-Content -LiteralPath $ledger -Tail 3 | ForEach-Object { $_ | ConvertFrom-Json })
        if ($checkEntries[0].check_metric -cne 'unverified=442' -or
            $checkEntries[1].check_metric -cne 'unverified=551' -or
            $checkEntries[2].check_metric -cne 'unverified=551' -or
            $checkEntries[2].check_summary -cne 'Product inventory still lacks evidence.') {
            throw 'Expected separate stall metrics and prompt summaries in the ledger'
        }
        $lastCheckLog = Get-Content -LiteralPath "$task/scratch/last-check.log" -Raw
        if ($lastCheckLog -notlike '*SWE_LOOP_METRIC=unverified=551*' -or
            $lastCheckLog -notlike '*SWE_LOOP_CHECK_SUMMARY=Product inventory still lacks evidence.*') {
            throw "Expected full check output in scratch/last-check.log: $lastCheckLog"
        }
        Remove-Item -LiteralPath $stop
        $env:SWE_LOOP_CHECK_CMD = 'exit 1'
        Test-Invocation check_resume 1 0 23
        $lastSeen = Get-Content -LiteralPath "$task/seen-prompts.txt" -Tail 1
        if ($lastSeen -cne 'Check status: last_exit=1 summary=Product inventory still lacks evidence.') {
            throw "Expected previous failed summary on restart, received '$lastSeen'"
        }
        $env:SWE_LOOP_CHECK_CMD = ''
        $env:SWE_LOOP_EARLY_EXIT_WARN_S = '300'
        Test-Invocation short_unchecked 1 0 24
    } finally {
        $env:SWE_LOOP_CHECK_CMD = $savedCheck
        $env:SWE_LOOP_MAX_STALL = $savedStall
        $env:SWE_LOOP_ITER_TIMEOUT_S = $savedTimeout
        $env:SWE_LOOP_EARLY_EXIT_WARN_S = $savedEarlyExitWarn
    }

    $savedBudget = $env:SWE_LOOP_BUDGET
    $savedIter = $env:SWE_LOOP_ITER
    $savedStopOnPass = $env:SWE_LOOP_STOP_ON_CHECK_PASS
    try {
        $env:SWE_LOOP_MAX_STALL = $null
        $env:SWE_LOOP_STOP_ON_CHECK_PASS = '1'
        $env:SWE_LOOP_ITER = '99'
        $trace = Join-Path $task 'prompt-trace'
        $env:SWE_LOOP_CHECK_CMD = 'if ($env:SWE_LOOP_BUDGET -or $env:SWE_LOOP_JOURNAL_DIR) { exit 7 }; Write-Output "SWE_LOOP_METRIC=checked-$env:SWE_LOOP_ITER"; exit 1'
        foreach ($limit in 5,10) {
            Remove-Item -LiteralPath $calls,$ledger,$trace -ErrorAction SilentlyContinue
            $env:SWE_LOOP_BUDGET = "$limit"
            Test-Invocation trace $limit 0 $limit
            $prompts = @(Get-Content -LiteralPath $trace)
            $fifth = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($prompts[4]))
            if ($prompts.Count -ne $limit -or !$fifth.Contains('Check status: last_exit=1 metric=checked-4')) {
                throw "Unexpected prompt trace with budget $limit"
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

        $env:SWE_LOOP_CHECK_CMD = 'if ($env:SWE_LOOP_ITER -eq "3") { exit 0 }; exit 1'
        foreach ($limit in 5,10) {
            Remove-Item -LiteralPath $calls,$ledger
            Test-Invocation trace_early $limit 0 3
            Remove-Item -LiteralPath $stop
        }
        Write-Output 'PASS PowerShell budgets 5 and 10 give identical first five prompts and both stop on success at three'
    } finally {
        $env:SWE_LOOP_CHECK_CMD = $savedCheck
        $env:SWE_LOOP_MAX_STALL = $savedStall
        $env:SWE_LOOP_STOP_ON_CHECK_PASS = $savedStopOnPass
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
    Test-Invocation missing 1 1 3
} finally {
    if ((Split-Path -Parent $base) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $base) -match '^swe-smoke-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $base -Recurse -Force
    }
}
