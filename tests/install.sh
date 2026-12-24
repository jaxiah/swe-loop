#!/usr/bin/env bash
# Test only in a disposable skills directory.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
src="$tmp/source copy"
skills="$tmp/test skills"
target="$skills/swe-loop"
mkdir -p "$src" "$target"
cp -R "$root"/{install.sh,SKILL.md,agents,docs,templates} "$src/"
install_skill() { bash "$src/install.sh" --skills-dir "$skills" "$@"; }
refuses() {
    local message=$1 output
    shift
    if output=$(install_skill "$@" 2>&1) || [[ $output != *"$message"* ]]; then
        echo "Expected refusal ($message), received $output" >&2
        exit 1
    fi
}
refuses 'Unmanaged destination' --update
rmdir "$target"
install_skill
install_skill
[[ ! -e $target/install.sh && -f $target/agents/openai.yaml && -f $target/docs/design.md && -f $target/docs/planner.md && -f $target/docs/hooks.md ]]
for name in loop.md verify.md loop.py hook.py loop.sh loop.ps1; do cmp "$target/templates/$name" "$src/templates/$name"; done
cp "$target/templates/loop.md" "$tmp/task.md"
echo 'new revision' >> "$src/templates/loop.md"
refuses 'Rerun with'
echo 'keep' > "$target/.local"
refuses 'Unexpected files' --update
rm "$target/.local"
install_skill --update
cmp "$target/templates/loop.md" "$src/templates/loop.md"
cmp "$tmp/task.md" "$root/templates/loop.md"
# Cross-version upgrade: manifest with an obsolete file and missing new file
mkdir -p "$target/legacy"
printf 'obsolete' > "$target/legacy/old.md"
rm -f "$target/docs/hooks.md"
hash_cmd=(sha256sum)
if ! command -v sha256sum >/dev/null; then hash_cmd=(shasum -a 256); fi
old_h=$("${hash_cmd[@]}" < "$target/legacy/old.md" | cut -c1-64 | tr 'a-f' 'A-F')
sed -E "s|\"docs/hooks.md\":\"[0-9A-Fa-f]{64}\"|\"legacy/old.md\":\"$old_h\"|" "$target/.swe-loop-install.json" > "$target/.swe-loop-install.json.new"
mv -f "$target/.swe-loop-install.json.new" "$target/.swe-loop-install.json"
install_skill --update
[[ ! -e $target/legacy && -f $target/docs/hooks.md ]]
echo 'local edit' >> "$target/docs/planner.md"
refuses 'Local edit' --update
echo 'PASS Bash installer, updates, cross-version migration, edit protection and independent snapshot'
