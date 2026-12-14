#!/bin/bash
# Exercise the build preflight against a disposable checkout and a genuinely
# different docs commit without disturbing the operator's checked-out source.
set -euo pipefail
tools=$(cd "$(dirname "$0")" && pwd)
cd "${SOURCE:-$tools/../..}"
src=$PWD
copy=$(mktemp -d)
trap 'rm -rf "$copy"' EXIT
git clone -q --no-hardlinks "$src" "$copy"
while read -r pin path; do
    git clone -q --no-hardlinks --no-checkout "$src/$path" "$copy/$path"
    git -C "$copy/$path" checkout -q --detach "$pin"
done < "$tools/pins"
export SOURCE=$copy
"$tools/build.sh" --check
good=$(git -C "$copy/docs" rev-parse HEAD)
bad=b5e5c1d9aaec03747f18da32d23ba1a865b3735a
if ! git -C "$copy/docs" cat-file -e "$bad^{commit}" 2>/dev/null; then
    git -C "$copy/docs" fetch --depth 1 https://github.com/friction2d/friction2d.github.io "$bad"
fi
git -C "$copy/docs" checkout -q --detach "$bad"
if "$tools/build.sh" --check 2>"$copy/check.log"; then
    echo "Unexpected acceptance of docs $bad" >&2
    exit 1
fi
grep -F "Submodule mismatch: docs (expected $good)" "$copy/check.log"
git -C "$copy/docs" checkout -q --detach "$good"
"$tools/build.sh" --check
