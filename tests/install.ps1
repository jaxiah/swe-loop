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
    foreach ($item in @('install.ps1','SKILL.md','planner.md','DESIGN.md','DESIGN_zh.md','templates','agents')) {
        Copy-Item -LiteralPath (Join-Path $root $item) -Destination $source -Recurse
    }
    [IO.Directory]::CreateDirectory($target) | Out-Null
    Assert-InstallRefused 'Unmanaged destination'
    [IO.Directory]::Delete($target)
    & "$source/install.ps1" -SkillsDir $skills
    & "$source/install.ps1" -SkillsDir $skills
    if (!(Test-Path "$target/agents/openai.yaml") -or (Test-Path "$target/install.ps1")) { throw 'Package contents' }
    foreach ($name in 'loop.md','loop.sh','loop.nu','loop.ps1') {
        if ((Get-FileHash "$target/templates/$name").Hash -ne (Get-FileHash "$source/templates/$name").Hash) {
            throw "Template mismatch for $name"
        }
    }
    # Recreate the eight-file snapshot from before the PowerShell launcher.
    $manifest = "$target/.swe-loop-install.json"
    $old = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $old.PSObject.Properties.Remove('templates/loop.ps1')
    [IO.File]::WriteAllText($manifest, ($old | ConvertTo-Json))
    Remove-Item -LiteralPath "$target/templates/loop.ps1"
    Assert-InstallRefused 'Rerun with' $false
    & "$source/install.ps1" -SkillsDir $skills -Update
    if (!(Test-Path "$target/templates/loop.ps1")) { throw 'Legacy migration failed' }
    Copy-Item -LiteralPath "$target/templates/loop.md" -Destination "$tmp/task.md"
    Add-Content -LiteralPath "$source/templates/loop.md" -Value 'new revision'
    Assert-InstallRefused 'Rerun with' $false
    [IO.File]::WriteAllText("$target/local.txt", 'keep')
    Assert-InstallRefused 'Unexpected files'
    Remove-Item -LiteralPath "$target/local.txt"
    if ($IsWindows) {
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
    Add-Content -LiteralPath "$target/planner.md" -Value 'local edit'
    Assert-InstallRefused 'Local edit'
    Write-Output 'PASS installer, update, local preservation and snapshot independence'
} finally {
    if ((Split-Path -Parent $tmp) -eq [IO.Path]::GetTempPath().TrimEnd('\','/') -and
        (Split-Path -Leaf $tmp) -match '^swe install [0-9a-f]{32}$') {
        Remove-Item -LiteralPath $tmp -Recurse -Force
    }
}
