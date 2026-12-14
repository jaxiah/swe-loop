# Install a self-contained snapshot of the Planner skill. PowerShell 5.1+.
[CmdletBinding()]
param(
    [string]$SkillsDir = $(if ($env:CODEX_HOME) { Join-Path $env:CODEX_HOME 'skills' } else { Join-Path $HOME '.codex/skills' }),
    [switch]$Update
)
$ErrorActionPreference = 'Stop'
$files = @('SKILL.md','agents/openai.yaml','planner.md','DESIGN.md','DESIGN_zh.md',
           'templates/loop.md','templates/loop.sh','templates/loop.nu')
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath((Join-Path $SkillsDir 'swe-loop'))
$marker = '.swe-loop-install.json'
function Get-SkillHashes([string]$Root) {
    $result = [ordered]@{}
    foreach ($name in $files) {
        $result[$name] = (Get-FileHash -LiteralPath (Join-Path $Root $name) -Algorithm SHA256).Hash
    }
    return $result
}
$hashes = Get-SkillHashes $PSScriptRoot
$exists = Test-Path -LiteralPath $target
if ($exists) {
    $manifest = Join-Path $target $marker
    if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw "Unmanaged destination: $target" }
    $original = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $installed = Get-SkillHashes $target
    $changed = $false
    foreach ($name in $files) {
        if ($installed[$name] -ne $original.$name) { throw "Local edit in $name. Preserve it before reinstalling." }
        if ($installed[$name] -ne $hashes[$name]) { $changed = $true }
    }
    if (!$changed) { Write-Output "Already current: $target"; return }
    if (!$Update) { throw 'Rerun with -Update to replace the installed snapshot.' }
    $entries = @(Get-ChildItem -LiteralPath $target -Recurse -Force)
    if (($entries.Count -ne ($files.Count + 3)) -or
        ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })) {
        throw "Unexpected files or links in $target. Preserve them before reinstalling."
    }
}
$parent = Split-Path -Parent $target
[IO.Directory]::CreateDirectory($parent) | Out-Null
$stage = Join-Path $parent ('.swe-loop-' + [guid]::NewGuid().ToString('N'))
$backup = "$stage.old"
try {
    foreach ($name in $files) {
        $dest = Join-Path $stage $name
        [IO.Directory]::CreateDirectory((Split-Path -Parent $dest)) | Out-Null
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $dest
        if ((Get-FileHash -LiteralPath $dest).Hash -ne $hashes[$name]) { throw "Copy failed: $name" }
    }
    [IO.File]::WriteAllText((Join-Path $stage $marker), ($hashes | ConvertTo-Json))
    if ($exists) { [IO.Directory]::Move($target, $backup) }
    try { [IO.Directory]::Move($stage, $target) }
    catch {
        if ($exists) { [IO.Directory]::Move($backup, $target) }
        throw
    }
    if ($exists) { Remove-Item -LiteralPath $backup -Recurse -Force }
    Write-Output "Installed swe-loop Planner: $target"
} finally {
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
