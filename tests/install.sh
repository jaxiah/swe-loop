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
cp -R "$root"/{install.sh,SKILL.md,planner.md,DESIGN.md,agents,docs,templates} "$src/"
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
[[ ! -e $target/install.sh && -f $target/agents/openai.yaml && -f $target/docs/hooks.md ]]
for name in loop.md loop.py hook.py loop.sh loop.ps1; do cmp "$target/templates/$name" "$src/templates/$name"; done
cp "$target/templates/loop.md" "$tmp/task.md"
echo 'new revision' >> "$src/templates/loop.md"
refuses 'Rerun with'
echo 'keep' > "$target/.local"
refuses 'Unexpected files' --update
rm "$target/.local"
install_skill --update
cmp "$target/templates/loop.md" "$src/templates/loop.md"
cmp "$tmp/task.md" "$root/templates/loop.md"
echo 'local edit' >> "$target/planner.md"
refuses 'Local edit' --update
echo 'PASS Bash installer, updates, edit protection and independent snapshot'
