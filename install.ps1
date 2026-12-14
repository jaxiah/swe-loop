# Install a self-contained snapshot of the Planner skill. PowerShell 5.1+.
[CmdletBinding()]
param(
    [string]$SkillsDir = $(if ($env:CODEX_HOME) { Join-Path $env:CODEX_HOME 'skills' } else { Join-Path $HOME '.codex/skills' }),
    [switch]$Update
)
$ErrorActionPreference = 'Stop'
$legacy = @('SKILL.md','agents/openai.yaml','planner.md','DESIGN.md','DESIGN_zh.md',
           'templates/loop.md','templates/loop.sh','templates/loop.nu')
$files = $legacy + 'templates/loop.ps1'
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath((Join-Path $SkillsDir 'swe-loop'))
$marker = '.swe-loop-install.json'
function Get-SkillHashes([string]$Root, [string[]]$Names) {
    $result = [ordered]@{}
    foreach ($name in $Names) {
        $result[$name] = (Get-FileHash -LiteralPath (Join-Path $Root $name) -Algorithm SHA256).Hash
    }
    return $result
}
$hashes = Get-SkillHashes $PSScriptRoot $files
$exists = Test-Path -LiteralPath $target
if ($exists) {
    $manifest = Join-Path $target $marker
    if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw "Unmanaged destination: $target" }
    $original = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $old = $files
    if ($original.PSObject.Properties.Name -cnotcontains 'templates/loop.ps1') { $old = $legacy }
    if (@($original.PSObject.Properties).Count -ne $old.Count) { throw 'Invalid installation manifest' }
    $installed = Get-SkillHashes $target $old
    $changed = $old.Count -ne $files.Count
    foreach ($name in $old) {
        if ($installed[$name] -ne $original.$name) { throw "Local edit in $name. Preserve it before reinstalling." }
        if ($installed[$name] -ne $hashes[$name]) { $changed = $true }
    }
    $entries = @(Get-ChildItem -LiteralPath $target -Recurse -Force)
    if (($entries.Count -ne ($old.Count + 3)) -or
        ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })) {
        throw "Unexpected files or links in $target. Preserve them before reinstalling."
    }
    if (!$changed) { Write-Output "Already current: $target"; return }
    if (!$Update) { throw 'Rerun with -Update to replace the installed snapshot.' }
}
$parent = Split-Path -Parent $target
[IO.Directory]::CreateDirectory($parent) | Out-Null
$stage = Join-Path $parent ('.swe-loop-' + [guid]::NewGuid().ToString('N'))
$keepStage = $false
try {
    foreach ($name in $files) {
        $dest = Join-Path $stage $name
        [IO.Directory]::CreateDirectory((Split-Path -Parent $dest)) | Out-Null
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $dest
        if ((Get-FileHash -LiteralPath $dest).Hash -ne $hashes[$name]) { throw "Copy failed: $name" }
    }
    [IO.File]::WriteAllText((Join-Path $stage $marker), ($hashes | ConvertTo-Json))
    if (!$exists) {
        [IO.Directory]::Move($stage, $target)
    } else {
        # An active Windows client can hold the skill directory open. Replace
        # only changed files, keep backups until the manifest is published.
        $applied = @()
        try {
            foreach ($name in ($files + $marker)) {
                if ($name -ne $marker -and $installed[$name] -eq $hashes[$name]) { continue }
                $src = Join-Path $stage $name
                $dest = Join-Path $target $name
                if ($name -eq $marker -or $installed.Contains($name)) {
                    [IO.File]::Replace($src, $dest, "$src.bak")
                } else {
                    [IO.File]::Move($src, $dest)
                }
                $applied = @($name) + $applied
            }
        } catch {
            $keepStage = $true
            foreach ($name in $applied) {
                $src = Join-Path $stage $name
                $dest = Join-Path $target $name
                if ([IO.File]::Exists("$src.bak")) { [IO.File]::Replace("$src.bak", $dest, $src) }
                else { [IO.File]::Move($dest, $src) }
            }
            $keepStage = $false
            throw
        }
    }
    Write-Output "Installed swe-loop Planner: $target"
} finally {
    if ($keepStage) { Write-Warning "Recovery files retained in $stage" }
    elseif (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
