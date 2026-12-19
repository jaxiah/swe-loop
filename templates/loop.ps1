# Thin wrapper around loop.py for PowerShell 7 and Windows PowerShell 5.1.
# Copy into <checkout>/.swe-loop/ beside loop.py and loop.md.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$py = $null
foreach ($candidate in @('python3', 'python')) {
    $cmd = Get-Command -Name $candidate -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) {
        & $cmd.Source -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
        if ($LASTEXITCODE -eq 0) { $py = $cmd.Source; break }
    }
}
if (!$py) {
    [Console]::Error.WriteLine('[swe-loop] Python 3.10+ (python3 or python) is required')
    exit 2
}

$onWindows = [IO.Path]::DirectorySeparatorChar -eq '\'
$engineName = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' }
              elseif ($onWindows) { 'pwsh.exe' }
              else { 'pwsh' }

$savedRaw = $env:SWE_LOOP_RAW_ARGS
$savedEngine = $env:SWE_LOOP_PS_ENGINE
try {
    # Pass argv as JSON strings so Windows PowerShell 5.1 never mangles quotes or drops empty args.
    $strArgs = @($args | ForEach-Object { if ($null -eq $_) { '' } else { "$_" } })
    $env:SWE_LOOP_RAW_ARGS = ConvertTo-Json -InputObject @{ argv = $strArgs } -Compress
    $env:SWE_LOOP_PS_ENGINE = Join-Path $PSHOME $engineName
    & $py -B (Join-Path $PSScriptRoot 'loop.py')
    exit $LASTEXITCODE
} finally {
    $env:SWE_LOOP_RAW_ARGS = $savedRaw
    $env:SWE_LOOP_PS_ENGINE = $savedEngine
}
