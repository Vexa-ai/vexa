#!/bin/sh
# Make the released flows image: the engine of v0.12.27, taken from its commit and not from the
# working tree. Needs git with that commit, and docker.
set -eu
[ $# = 1 ] || { echo "usage: $0 <image:tag>" >&2; exit 2; }
commit=f64a7653acdd845224f6d7de16b58c081ff7234c
here=$(cd "$(dirname "$0")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)
git -C "$root" cat-file -e "$commit^{commit}" 2>/dev/null || {
  echo "commit $commit is not in this checkout: a shallow clone leaves it out (git fetch --unshallow)" >&2; exit 1; }
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
git -C "$root" -c tar.umask=022 archive --output "$context/source.tar" "$commit" core/flows behavior
tar -xpf "$context/source.tar" -C "$context"
rm "$context/source.tar"
cp "$here/pyproject.toml" "$here/uv.lock" "$context/"
docker build -f "$here/Dockerfile" -t "$1" "$context"
