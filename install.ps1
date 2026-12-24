# Install a self-contained snapshot of the Planner skill. PowerShell 5.1+.
[CmdletBinding()]
param(
    [string]$SkillsDir = $(if ($env:CODEX_HOME) { Join-Path $env:CODEX_HOME 'skills' } else { Join-Path $HOME '.codex/skills' }),
    [switch]$Update
)
$ErrorActionPreference = 'Stop'
$files = @('SKILL.md','agents/openai.yaml',
           'docs/design.md','docs/planner.md','docs/hooks.md',
           'templates/loop.md','templates/verify.md','templates/loop.py','templates/hook.py',
           'templates/loop.sh','templates/loop.ps1')
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath((Join-Path $SkillsDir 'swe-loop'))
$marker = '.swe-loop-install.json'
function Get-SkillHashes([string]$Root, [string[]]$Names) {
    $result = [ordered]@{}
    foreach ($name in $Names) {
        $full = Join-Path $Root $name
        if (!(Test-Path -LiteralPath $full -PathType Leaf) -or
            ((Get-Item -LiteralPath $full -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Missing file or link: $name"
        }
        $result[$name] = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
    }
    return $result
}
$hashes = Get-SkillHashes $PSScriptRoot $files
$exists = Test-Path -LiteralPath $target
$oldFiles = @()
$installed = [ordered]@{}
if ($exists) {
    $manifest = Join-Path $target $marker
    if (!(Test-Path -LiteralPath $manifest -PathType Leaf) -or
        ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Item -LiteralPath $manifest -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unmanaged destination: $target"
    }
    $original = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $oldFiles = @($original.PSObject.Properties | ForEach-Object { $_.Name })
    if ($oldFiles.Count -eq 0) { throw 'Invalid installation manifest' }
    foreach ($name in $oldFiles) {
        if ($name -match '(^|[\\/])\.\.([\\/]|$)' -or $name -match '^[\\/]' -or $name -match ':') {
            throw 'Invalid installation manifest'
        }
        $full = Join-Path $target $name
        if (!(Test-Path -LiteralPath $full -PathType Leaf) -or
            ((Get-Item -LiteralPath $full -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Local edit in $name. Preserve it before reinstalling."
        }
        $actualHash = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
        if ($actualHash -ne $original.$name) {
            throw "Local edit in $name. Preserve it before reinstalling."
        }
        $installed[$name] = $actualHash
    }
    $allowedRel = New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    [void]$allowedRel.Add($marker)
    foreach ($name in $oldFiles) {
        $norm = $name -replace '\\', '/'
        [void]$allowedRel.Add($norm)
        $parts = $norm -split '/'
        for ($d = 0; $d -lt $parts.Count - 1; $d++) {
            [void]$allowedRel.Add(($parts[0..$d] -join '/'))
        }
    }
    $targetPrefix = $target.TrimEnd('\', '/')
    $entries = @(Get-ChildItem -LiteralPath $target -Recurse -Force)
    foreach ($entry in $entries) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Unexpected files or links in $target. Preserve them before reinstalling."
        }
        $rel = $entry.FullName.Substring($targetPrefix.Length).TrimStart('\', '/') -replace '\\', '/'
        if (!$allowedRel.Contains($rel)) {
            throw "Unexpected files or links in $target. Preserve them before reinstalling."
        }
    }
    $changed = ($oldFiles.Count -ne $files.Count)
    if (!$changed) {
        for ($idx = 0; $idx -lt $files.Count; $idx++) {
            $name = $files[$idx]
            if ($oldFiles[$idx] -cne $name -or $installed[$name] -ne $hashes[$name]) {
                $changed = $true
                break
            }
        }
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
        # changed files, add new files, remove obsolete files, and publish the
        # manifest last with full rollback on failure.
        $replaced = @()
        $added = @()
        $removed = @()
        $toRemove = @($oldFiles | Where-Object { $_ -notin $files })
        try {
            foreach ($name in $files) {
                $src = Join-Path $stage $name
                $dest = Join-Path $target $name
                [IO.Directory]::CreateDirectory((Split-Path -Parent $dest)) | Out-Null
                if ($installed.Contains($name)) {
                    if ($installed[$name] -eq $hashes[$name]) { continue }
                    [IO.File]::Replace($src, $dest, "$src.bak")
                    $replaced = @($name) + $replaced
                } else {
                    [IO.File]::Move($src, $dest)
                    $added = @($name) + $added
                }
            }
            foreach ($name in $toRemove) {
                $dest = Join-Path $target $name
                $bak = Join-Path $stage (Join-Path '.removed' $name)
                [IO.Directory]::CreateDirectory((Split-Path -Parent $bak)) | Out-Null
                [IO.File]::Move($dest, $bak)
                $removed = @($name) + $removed
            }
            [IO.File]::Replace((Join-Path $stage $marker), (Join-Path $target $marker), (Join-Path $stage "$marker.bak"))
            $replaced = @($marker) + $replaced
            # Prune now-empty obsolete subdirectories.
            $dirs = @(Get-ChildItem -LiteralPath $target -Directory -Recurse -Force | Sort-Object { $_.FullName.Length } -Descending)
            foreach ($dir in $dirs) {
                if (@(Get-ChildItem -LiteralPath $dir.FullName -Force).Count -eq 0) {
                    [IO.Directory]::Delete($dir.FullName)
                }
            }
        } catch {
            $keepStage = $true
            foreach ($name in $replaced) {
                $src = Join-Path $stage $name
                $dest = Join-Path $target $name
                [IO.File]::Replace("$src.bak", $dest, $src)
            }
            foreach ($name in $added) {
                $dest = Join-Path $target $name
                if (Test-Path -LiteralPath $dest -PathType Leaf) { Remove-Item -LiteralPath $dest -Force }
            }
            foreach ($name in $removed) {
                $dest = Join-Path $target $name
                $bak = Join-Path $stage (Join-Path '.removed' $name)
                [IO.Directory]::CreateDirectory((Split-Path -Parent $dest)) | Out-Null
                [IO.File]::Move($bak, $dest)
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
