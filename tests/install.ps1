# Exercise installation and updates in an isolated path with spaces.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("swe install " + [guid]::NewGuid().ToString('N'))
$source = Join-Path $tmp 'source'
$skills = Join-Path $tmp 'skills'
$target = Join-Path $skills 'swe-loop'
function Assert-InstallRefused([string]$Message, [bool]$Update = $true) {
    try { & "$source/install.ps1" -SkillsDir $skills -Update:$Update }
    catch {
        if ($_.Exception.Message -like "*$Message*") { return }
        throw
    }
    throw "Expected refusal: $Message"
}
try {
    [IO.Directory]::CreateDirectory($source) | Out-Null
    foreach ($item in @('install.ps1','SKILL.md','docs','templates','agents')) {
        Copy-Item -LiteralPath (Join-Path $root $item) -Destination $source -Recurse
    }
    [IO.Directory]::CreateDirectory($target) | Out-Null
    Assert-InstallRefused 'Unmanaged destination'
    [IO.Directory]::Delete($target)
    & "$source/install.ps1" -SkillsDir $skills
    & "$source/install.ps1" -SkillsDir $skills
    if (!(Test-Path "$target/agents/openai.yaml") -or
        !(Test-Path "$target/docs/design.md") -or
        !(Test-Path "$target/docs/planner.md") -or
        !(Test-Path "$target/docs/hooks.md") -or
        !(Test-Path "$target/templates/loop.py") -or
        !(Test-Path "$target/templates/hook.py") -or
        (Test-Path "$target/install.ps1")) { throw 'Package contents' }
    foreach ($name in 'loop.md','verify.md','loop.py','hook.py','loop.sh','loop.ps1') {
        if ((Get-FileHash "$target/templates/$name").Hash -ne (Get-FileHash "$source/templates/$name").Hash) {
            throw "Template mismatch for $name"
        }
    }
    Copy-Item -LiteralPath "$target/templates/loop.md" -Destination "$tmp/task.md"
    Add-Content -LiteralPath "$source/templates/loop.md" -Value 'new revision'
    Assert-InstallRefused 'Rerun with' $false
    [IO.File]::WriteAllText("$target/local.txt", 'keep')
    Assert-InstallRefused 'Unexpected files'
    Remove-Item -LiteralPath "$target/local.txt"
    if ([IO.Path]::DirectorySeparatorChar -eq '\') {
        # Simulate an interrupted update after the first changed file.
        $before = (Get-FileHash "$target/SKILL.md").Hash
        Add-Content -LiteralPath "$source/SKILL.md" -Value 'changed entry point'
        $locked = [IO.File]::OpenRead("$target/templates/loop.md")
        $failed = $false
        try { & "$source/install.ps1" -SkillsDir $skills -Update }
        catch { $failed = $true }
        finally { $locked.Dispose() }
        if (!$failed -or $before -ne (Get-FileHash "$target/SKILL.md").Hash) { throw 'Rollback failed' }
    }
    & "$source/install.ps1" -SkillsDir $skills -Update
    if ((Get-FileHash "$target/templates/loop.md").Hash -ne (Get-FileHash "$source/templates/loop.md").Hash) { throw 'Update failed' }
    if ((Get-FileHash "$tmp/task.md").Hash -ne (Get-FileHash "$root/templates/loop.md").Hash) { throw 'Task changed' }

    # Cross-version upgrade: manifest with a removed legacy file and missing new file
    [IO.Directory]::CreateDirectory("$target/legacy") | Out-Null
    [IO.File]::WriteAllText("$target/legacy/old.md", 'obsolete')
    $oldHash = (Get-FileHash "$target/legacy/old.md" -Algorithm SHA256).Hash
    Remove-Item -LiteralPath "$target/docs/hooks.md"
    $migManifest = [ordered]@{}
    $curManifest = Get-Content -LiteralPath "$target/.swe-loop-install.json" -Raw | ConvertFrom-Json
    foreach ($p in $curManifest.PSObject.Properties) {
        if ($p.Name -ne 'docs/hooks.md') { $migManifest[$p.Name] = $p.Value }
    }
    $migManifest['legacy/old.md'] = $oldHash
    [IO.File]::WriteAllText("$target/.swe-loop-install.json", ($migManifest | ConvertTo-Json))
    & "$source/install.ps1" -SkillsDir $skills -Update
    if ((Test-Path "$target/legacy") -or !(Test-Path "$target/docs/hooks.md")) { throw 'Cross-version manifest migration failed' }

    Add-Content -LiteralPath "$target/docs/planner.md" -Value 'local edit'
    Assert-InstallRefused 'Local edit'
    Write-Output 'PASS installer, update, cross-version migration, local preservation and snapshot independence'
} finally {
    if ((Split-Path -Parent $tmp) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $tmp) -match '^swe install [0-9a-f]{32}$') {
        Remove-Item -LiteralPath $tmp -Recurse -Force
    }
}
