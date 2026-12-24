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
files=(SKILL.md agents/openai.yaml
       docs/design.md docs/planner.md docs/hooks.md
       templates/loop.md templates/verify.md templates/loop.py templates/hook.py
       templates/loop.sh templates/loop.ps1)
hash=(sha256sum)
if ! command -v sha256sum >/dev/null; then hash=(shasum -a 256); fi

# Both installers emit the same ordered JSON object. Hash stdin to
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

contains_item() {
    local needle=$1 item
    shift
    for item in "$@"; do
        [[ $item == "$needle" ]] && return 0
    done
    return 1
}

wanted=$(manifest "$root" "${files[@]}")
existing=no
old_files=()
if [[ -e $target || -L $target ]]; then
    [[ -d $target && ! -L $target && -f $target/$marker && ! -L $target/$marker ]] ||
        die "Unmanaged destination: $target"
    original=$(tr -d '[:space:]' < "$target/$marker")
    [[ $original =~ ^\{\"[^\"]+\":\"[0-9A-Fa-f]{64}\"(,\"[^\"]+\":\"[0-9A-Fa-f]{64}\")*\}$ ]] ||
        die 'Invalid installation manifest'
    body=${original#\{}
    body=${body%\}}
    IFS=',' read -r -a pairs <<< "$body"
    for pair in "${pairs[@]}"; do
        key=${pair%%\":*}
        key=${key#\"}
        [[ -n $key && $key != /* && $key != *\\* && $key != *..* ]] || die 'Invalid installation manifest'
        old_files+=("$key")
    done
    installed=$(manifest "$target" "${old_files[@]}")
    [[ $installed == "$original" ]] || die 'Local edit or invalid installation manifest'

    allowed=("$marker")
    for name in "${old_files[@]}"; do
        allowed+=("$name")
        parent=${name%/*}
        while [[ $parent != "$name" && -n $parent ]]; do
            if ! contains_item "$parent" "${allowed[@]}"; then allowed+=("$parent"); fi
            next=${parent%/*}
            [[ $next != "$parent" ]] || break
            parent=$next
        done
    done
    while IFS= read -r entry; do
        rel=${entry#"$target"/}
        [[ ! -L $entry ]] || die "Unexpected files in $target"
        contains_item "$rel" "${allowed[@]}" || die "Unexpected files in $target"
    done < <(find "$target" -mindepth 1)

    if [[ $installed == "$wanted" ]]; then echo "Already current: $target"; exit 0; fi
    [[ $update == yes ]] || die 'Rerun with --update to replace the installed snapshot.'
    existing=yes
fi

stage=$(mktemp -d "$skills/.swe-loop-XXXXXXXX")
publishing=no
added_files=()
cleanup() {
    if [[ $publishing == yes ]]; then
        for name in "${old_files[@]}" "$marker"; do
            if [[ -f "$stage/.bak/$name" ]]; then
                mkdir -p -- "$(dirname -- "$target/$name")"
                mv -f -- "$stage/.bak/$name" "$target/$name" || die "Recovery files retained in $stage"
            fi
        done
        for name in "${added_files[@]}"; do
            rm -f -- "$target/$name"
        done
    fi
    if [[ -d $stage ]]; then rm -rf -- "$stage"; fi
}
trap cleanup EXIT
mkdir "$stage/agents" "$stage/docs" "$stage/templates"
for name in "${files[@]}"; do cp -- "$root/$name" "$stage/$name"; done
copied=$(manifest "$stage" "${files[@]}")
[[ $copied == "$wanted" ]] || die 'Copy verification failed'
printf '%s\n' "$wanted" > "$stage/$marker"
if [[ $existing == no ]]; then
    mv -- "$stage" "$target"
else
    # Keep a watched directory in place. Support added/removed files across
    # versions and publish the manifest last.
    for name in "${old_files[@]}" "$marker"; do
        mkdir -p -- "$(dirname -- "$stage/.bak/$name")"
        cp -p -- "$target/$name" "$stage/.bak/$name"
    done
    publishing=yes
    for name in "${files[@]}"; do
        mkdir -p -- "$(dirname -- "$target/$name")"
        if [[ -f "$stage/.bak/$name" ]]; then
            if cmp -s "$stage/$name" "$stage/.bak/$name"; then continue; fi
        else
            added_files+=("$name")
        fi
        mv -f -- "$stage/$name" "$target/$name"
    done
    for name in "${old_files[@]}"; do
        if ! contains_item "$name" "${files[@]}"; then
            rm -f -- "$target/$name"
        fi
    done
    mv -f -- "$stage/$marker" "$target/$marker"
    find "$target" -mindepth 1 -type d -empty -delete
    publishing=no
fi
echo "Installed swe-loop Planner: $target"
