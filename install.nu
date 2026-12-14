# Usage: nu install.nu [--skills-dir DIR] [--update]
const root = path self .
const legacy = [
    SKILL.md agents/openai.yaml planner.md DESIGN.md DESIGN_zh.md
    templates/loop.md templates/loop.sh templates/loop.nu
]
const files = [...$legacy templates/loop.ps1]
const marker = '.swe-loop-install.json'

def hashes [dir: string, names: list<string>] {
    $names | reduce --fold {} {|name, result|
        let file = ($dir | path join $name)
        if ($file | path type) != file { error make $"Missing file or link: ($name)" }
        let digest = (open --raw $file | hash sha256 | str uppercase)
        $result | insert $name $digest
    }
}

def main [--skills-dir: string, --update] {
    let home = ($env.CODEX_HOME? | default -e ('~' | path join '.codex'))
    let parent = ($skills_dir | default ($home | path join skills) | path expand)
    let target = ($parent | path join swe-loop)
    let wanted = (hashes $root $files)
    let exists = (($target | path type) != null)
    if $exists {
        let manifest = ($target | path join $marker)
        if ($target | path type) != dir or ($manifest | path type) != file {
            error make $"Unmanaged destination: ($target)"
        }
        mut count = (ls -a $target | length)
        for sub in [agents templates] {
            let folder = ($target | path join $sub)
            if ($folder | path type) != dir { error make $"Unexpected directory or link: ($sub)" }
            $count += (ls -a $folder | length)
        }
        let original = (open --raw $manifest | from json)
        let old = if 'templates/loop.ps1' in $original { $files } else { $legacy }
        let installed = (hashes $target $old)
        if $installed != $original { error make 'Local edit or invalid installation manifest' }
        if $count != (($old | length) + 3) { error make $"Unexpected files in ($target)" }
        if $installed == $wanted { print $"Already current: ($target)"; return }
        if not $update { error make 'Rerun with --update to replace the installed snapshot.' }
    }

    mkdir $parent
    let stage = (mktemp -d -p $parent '.swe-loop-XXXXXXXX')
    let publish = [...$files $marker]
    try {
        mkdir ($stage | path join agents) ($stage | path join templates)
        for name in $files { cp ($root | path join $name) ($stage | path join $name) }
        if (hashes $stage $files) != $wanted { error make 'Copy verification failed' }
        $wanted | to json | save --raw ($stage | path join $marker)
        if $exists {
            for name in $publish {
                let dest = ($target | path join $name)
                if ($dest | path exists) { cp $dest ($stage | path join $"($name).bak") }
            }
        } else {
            mv $stage $target
        }
    } catch {|err|
        if ($stage | path exists) { rm --permanent -r $stage }
        error make $err.msg
    }
    # Keep the directory stable for active clients. A missing staged file
    # identifies a successful move if a later replacement fails.
    if $exists {
        try {
            for name in $publish {
                let src = ($stage | path join $name)
                let dest = ($target | path join $name)
                if ($dest | path exists) and (open --raw $src) == (open --raw $dest) { continue }
                mv -f $src $dest
            }
        } catch {|err|
            for name in $publish {
                let src = ($stage | path join $name)
                if ($src | path exists) { continue }
                let dest = ($target | path join $name)
                let backup = $"($src).bak"
                if ($backup | path exists) { mv -f $backup $dest } else { mv $dest $src }
            }
            rm --permanent -r $stage
            error make $err.msg
        }
        rm --permanent -r $stage
    }
    print $"Installed swe-loop Planner: ($target)"
}
