#!/usr/bin/env bash
# Usage: bash install.sh [--skills-dir DIR] [--update]
set -euo pipefail
die() { printf '%s\n' "$*" >&2; exit 1; }
skills="${CODEX_HOME:-$HOME/.codex}/skills"
update=no
while (( $# )); do
    case $1 in
        --skills-dir) [[ -n ${2:-} ]] || die 'Missing skills directory'; skills=$2; shift 2 ;;
        --update) update=yes; shift ;;
        *) die 'Usage: bash install.sh [--skills-dir DIR] [--update]' ;;
    esac
done
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if command -v cygpath >/dev/null; then skills=$(cygpath -u "$skills"); fi
mkdir -p -- "$skills"
skills=$(cd -- "$skills" && pwd -P)
target=$skills/swe-loop
marker=.swe-loop-install.json
legacy=(SKILL.md agents/openai.yaml planner.md DESIGN.md DESIGN_zh.md
        templates/loop.md templates/loop.sh templates/loop.nu)
files=("${legacy[@]}" templates/loop.ps1)
hash=(sha256sum)
if ! command -v sha256sum >/dev/null; then hash=(shasum -a 256); fi

# The three installers emit the same ordered JSON object. Hash stdin to
# avoid filename escaping differences across sha256sum implementations.
manifest() {
    local dir=$1 name digest comma=''
    shift
    printf '{'
    for name in "$@"; do
        [[ -f "$dir/$name" && ! -L "$dir/$name" ]] || die "Missing file or link: $name"
        digest=$("${hash[@]}" < "$dir/$name" | cut -c1-64 | tr 'a-f' 'A-F') || exit 1
        printf '%s"%s":"%s"' "$comma" "$name" "$digest"
        comma=,
    done
    printf '}'
}
wanted=$(manifest "$root" "${files[@]}")
existing=no
if [[ -e $target || -L $target ]]; then
    [[ -d $target && ! -L $target && -f $target/$marker && ! -L $target/$marker ]] ||
        die "Unmanaged destination: $target"
    for sub in agents templates; do
        [[ -d $target/$sub && ! -L $target/$sub ]] || die "Unexpected directory or link: $sub"
    done
    original=$(tr -d '[:space:]' < "$target/$marker")
    old=("${files[@]}")
    if [[ $original != *'"templates/loop.ps1"'* ]]; then old=("${legacy[@]}"); fi
    installed=$(manifest "$target" "${old[@]}")
    [[ $installed == "$original" ]] || die 'Local edit or invalid installation manifest'
    shopt -s dotglob nullglob
    entries=("$target"/* "$target"/templates/* "$target"/agents/*)
    (( ${#entries[@]} == ${#old[@]} + 3 )) || die "Unexpected files in $target"
    if [[ $installed == "$wanted" ]]; then echo "Already current: $target"; exit 0; fi
    [[ $update == yes ]] || die 'Rerun with --update to replace the installed snapshot.'
    existing=yes
fi

stage=$(mktemp -d "$skills/.swe-loop-XXXXXXXX")
publishing=no
cleanup() {
    if [[ $publishing == yes ]]; then
        for name in "${files[@]}" "$marker"; do
            [[ ! -e $stage/$name ]] || continue
            if [[ -f $stage/$name.bak ]]; then
                mv -f -- "$stage/$name.bak" "$target/$name" || die "Recovery files retained in $stage"
            else
                mv -- "$target/$name" "$stage/$name" || die "Recovery files retained in $stage"
            fi
        done
    fi
    if [[ -d $stage ]]; then rm -rf -- "$stage"; fi
}
trap cleanup EXIT
mkdir "$stage/agents" "$stage/templates"
for name in "${files[@]}"; do cp -- "$root/$name" "$stage/$name"; done
copied=$(manifest "$stage" "${files[@]}")
[[ $copied == "$wanted" ]] || die 'Copy verification failed'
printf '%s\n' "$wanted" > "$stage/$marker"
if [[ $existing == no ]]; then
    mv -- "$stage" "$target"
else
    # Keep a watched directory in place. Publish the manifest last.
    for name in "${old[@]}" "$marker"; do cp -p -- "$target/$name" "$stage/$name.bak"; done
    publishing=yes
    for name in "${files[@]}" "$marker"; do
        if [[ -f $stage/$name.bak ]] && cmp -s "$stage/$name" "$stage/$name.bak"; then continue; fi
        mv -f -- "$stage/$name" "$target/$name"
    done
    publishing=no
fi
echo "Installed swe-loop Planner: $target"
