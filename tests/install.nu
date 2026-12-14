# Test only in a disposable skills directory.
const root = path self ..
def check [source: string, skills: string, update: bool, expected: string] {
    let flags = if $update { ['--update'] } else { [] }
    let result = (run-external -- $nu.current-exe -n ($source | path join install.nu) --skills-dir $skills ...$flags | complete)
    if $expected == '' {
        if $result.exit_code != 0 { error make $result.stderr }
    } else if $result.exit_code == 0 or $expected not-in $result.stderr {
        error make $"Expected refusal '($expected)', received ($result.stderr) ($result.stdout)"
    }
}

def suite [tmp: string] {
    let src = ($tmp | path join 'source copy')
    let skills = ($tmp | path join 'test skills')
    let target = ($skills | path join swe-loop)
    mkdir $src $target
    for item in [install.nu SKILL.md planner.md DESIGN.md DESIGN_zh.md templates agents] {
        cp -r ($root | path join $item) $src
    }
    check $src $skills true 'Unmanaged destination'
    rm --permanent -r $target
    check $src $skills false ''
    check $src $skills false ''
    if ($target | path join install.nu | path exists) { error make 'Installer should not be bundled' }
    for name in [agents/openai.yaml templates/loop.md templates/loop.sh templates/loop.nu templates/loop.ps1] {
        if (open --raw ($target | path join $name)) != (open --raw ($src | path join $name)) { error make $"Copy mismatch: ($name)" }
    }
    let instance = ($tmp | path join task.md)
    let template = ($target | path join templates loop.md)
    cp $template $instance
    'new revision' | save --append ($src | path join templates loop.md)
    check $src $skills false 'Rerun with'
    'keep' | save ($target | path join .local)
    check $src $skills true 'Unexpected files'
    rm --permanent ($target | path join .local)
    check $src $skills true ''
    if (open --raw $template) != (open --raw ($src | path join templates loop.md)) { error make 'Update failed' }
    if (open --raw $instance) != (open --raw ($root | path join templates loop.md)) { error make 'Task changed' }
    'local edit' | save --append ($target | path join planner.md)
    check $src $skills true 'Local edit'
    print 'PASS Nushell installer, updates, edit protection and independent snapshot'
}

let tmp = (mktemp -d)
try { suite $tmp } catch {|err|
    rm --permanent -r $tmp
    error make $err.msg
}
rm --permanent -r $tmp
