# Run with pwsh or Windows PowerShell (powershell.exe).
# Use raw arguments so backend switches cannot bind to launcher parameters.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
function Show-Usage {
    [Console]::Error.WriteLine('Usage: pwsh|powershell.exe -NoProfile -File loop.ps1 N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]')
    [Console]::Error.WriteLine('       pwsh|powershell.exe -NoProfile -File loop.ps1 N AGENT --raw ARG ...')
    exit 2
}

function Invoke-WindowsExecutable([string]$Executable, [string[]]$Arguments, [ref]$ExitCode, [string]$ShimInvocation) {
    # Supply a Windows command line directly so legacy PowerShell cannot strip
    # literal quotes, drop empty arguments, or split the multiline prompt.
    $startInfo = New-Object Diagnostics.ProcessStartInfo
    $startInfo.FileName = $Executable
    $startInfo.WorkingDirectory = (Get-Location).ProviderPath
    $startInfo.Arguments = ($Arguments | ForEach-Object {
        '"' + ($_ -replace '(\\*)"', '$1$1\"' -replace '(\\+)\z', '$1$1') + '"'
    }) -join ' '
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardOutput = $true
    if ($ShimInvocation) { $startInfo.EnvironmentVariables['SWE_LOOP_SHIM_INVOCATION'] = $ShimInvocation }
    $process = [Diagnostics.Process]::Start($startInfo)
    try {
        while ($null -ne ($line = $process.StandardOutput.ReadLine())) { $line }
        $process.WaitForExit()
        $ExitCode.Value = $process.ExitCode
    } finally {
        $process.Dispose()
    }
}

$budget = 0
if ($args.Count -lt 2 -or $args[0] -notmatch '^[1-9][0-9]*$' -or
    ![int]::TryParse($args[0], [ref]$budget)) {
    Show-Usage
}
$task = $PSScriptRoot
$onWindows = [IO.Path]::DirectorySeparatorChar -eq '\'
$engineName = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' }
              elseif ($onWindows) { 'pwsh.exe' }
              else { 'pwsh' }
$agent = $args[1]
$backendArgs = @($args | Select-Object -Skip 2)
$notBefore = $env:SWE_LOOP_NOT_BEFORE
$deadline = $env:SWE_LOOP_DEADLINE
if (($notBefore -and $notBefore -cnotmatch '^[1-9][0-9]{0,9}\z') -or
    ($deadline -and $deadline -cnotmatch '^[1-9][0-9]{0,9}\z') -or
    ($notBefore -and $deadline -and [long]$notBefore -ge [long]$deadline)) {
    [Console]::Error.WriteLine('[swe-loop] invalid launch window: use ordered positive Unix seconds')
    exit 2
}

# Inspect the name for dispatch and keep the original command for lookup.
$name = ($agent -split '[/\\]')[-1] -replace '\.(exe|cmd|bat|ps1|com|sh)$'
$family = switch -Regex ($name) {
    '(^|-)codex$'   { 'codex' }
    '(^|-)claude$'  { 'claude' }
    '(^|-)copilot$' { 'copilot' }
}
$first = $backendArgs[0]
$yolo = if ($first -ceq '--yolo') {
    switch ($family) {
        codex  { '--yolo' }
        claude { '--dangerously-skip-permissions' }
    }
}
if ($yolo) {
    $backendArgs = @($backendArgs | Select-Object -Skip 1)
    $first = $backendArgs[0]
    if (($first -cmatch '^-.+' -and $first -cne '--') -or
        ($family -eq 'codex' -and $first -cin 'exec', 'e')) { Show-Usage }
}
$shorthand = $false
if ($family -and $first -ceq '--raw') {
    $backendArgs = @($backendArgs | Select-Object -Skip 1)
} elseif ($family -and ($first -cnotmatch '^-.+' -or $first -ceq '--') -and
    !($family -eq 'codex' -and $first -cin 'exec', 'e')) {
    $shorthand = $true
    $separator = [Array]::IndexOf($backendArgs, '--')
    if ($separator -lt 0) { $separator = $backendArgs.Count }
    if ($separator -gt 2) { Show-Usage }
    $model = if ($separator -ge 1) { $backendArgs[0] }
    $effort = if ($separator -ge 2) { $backendArgs[1] }
    if ($effort -and $effort -cnotmatch '^[a-z][a-z0-9_-]*$') { Show-Usage }
    $extra = @($backendArgs | Select-Object -Skip ($separator + 1))
    $backendArgs = @(
        if ($family -eq 'codex') { 'exec' }
        if ($yolo) { $yolo }
        if ($model -and $model -ne '-') { '--model'; $model }
        if ($effort) {
            switch ($family) {
                codex   { '-c'; "model_reasoning_effort=$effort" }
                claude  { '--effort'; $effort }
                copilot { '--reasoning-effort'; $effort }
            }
        }
        $extra
        if ($family -ne 'codex') { '-p' }
    )
}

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
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        $reason = if ($notBefore -and $now -lt [long]$notBefore) { 'before_window' }
                  elseif ($deadline -and $now -ge [long]$deadline) { 'window_closed' }
        if ($reason) {
            [Console]::Error.WriteLine("[swe-loop] batch used=$($i-1)/$budget reason=$reason")
            exit 0
        }
        $command = Get-Command -Name $agent -CommandType Application,ExternalScript -ErrorAction Stop | Select-Object -First 1
        [Console]::Error.WriteLine("[swe-loop] invocation $i/$budget started_epoch=$now")
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $batchWrapper = $onWindows -and $command.Source -match '\.(cmd|bat)$'
        if ($batchWrapper -and $shorthand) {
            # Windows batch wrappers cannot safely forward a multiline argument.
            $stdinArgs = @(switch ($family) {
                codex { @($backendArgs) + @('-') }
                claude { $backendArgs }
                copilot { $backendArgs | Select-Object -SkipLast 1 }
            })
            $OutputEncoding = [Text.UTF8Encoding]::new($false)
            $promptText | & $command.Source @stdinArgs
            $code = $LASTEXITCODE
        } else {
            $executable = $command.Source
            $argv = $backendArgs + @($promptText)
            $shimInvocation = $null
            if ($command.CommandType -eq 'ExternalScript') {
                # Run a PowerShell shim in a fresh process of the current edition.
                if ($PSVersionTable.PSEdition -eq 'Desktop') {
                    # Windows PowerShell's -File parser treats a lone '-' as an invalid parameter.
                    $shimInvocation = ConvertTo-Json -InputObject (@($executable) + $argv) -Compress
                    $argv = @('-NoProfile', '-Command', @'
$invocation = ConvertFrom-Json -InputObject $env:SWE_LOOP_SHIM_INVOCATION
Remove-Item Env:SWE_LOOP_SHIM_INVOCATION
$backend = $invocation[0]
$forward = @($invocation | Select-Object -Skip 1)
& $backend @forward
if (!$?) {
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    exit 1
}
'@)
                } else {
                    $argv = @('-NoProfile', '-File', $executable) + $argv
                }
                $executable = Join-Path $PSHOME $engineName
            }
            if ($onWindows -and !$batchWrapper) {
                $code = 0
                Invoke-WindowsExecutable $executable $argv ([ref]$code) $shimInvocation
            } else {
                & $executable @argv
                $code = $LASTEXITCODE
            }
        }
        $seconds = [Math]::Floor($clock.Elapsed.TotalSeconds)
        [Console]::Error.WriteLine("[swe-loop] result invocation=$i/$budget exit=$code elapsed_s=$seconds")
        if ($code -ne 0) {
            if (Test-Path -LiteralPath $stop) {
                [Console]::Error.WriteLine('[swe-loop] stop_file present_after_backend_error=true')
            }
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
