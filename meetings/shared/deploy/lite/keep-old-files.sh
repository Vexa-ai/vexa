#!/usr/bin/env bash
# Copy what only an older Lite container holds out of it, before the container is removed.
#
#   keep-old-files.sh <container>        the Makefile's `up` and `down` run it just before `docker rm -f`
#
# Up to 0.14 Lite kept the agent's workspaces in /workspaces and Valkey's store in /var/lib/redis, both inside
# the container and in no volume: removing the container deletes them for good. 0.15 has no /workspaces, so a
# container without one is left alone. The container is stopped first, so that nothing is copied half-written.
#
# The copies are tar files (owners, modes and links stay as they were) in a new folder, vexa-lite-files-<UTC time>,
# in KEEP_IN or your home. Only you can open the folder and the files, from the moment they are made. A copy has
# the name *.part until it is whole and was read back. Exit 1, with the container still there, when one fails.
set -uo pipefail
app="${1:?usage: keep-old-files.sh <container>}"
folder="${KEEP_IN:-$HOME}/vexa-lite-files-$(date -u +%Y%m%dT%H%M%SZ)"

stop() {
  echo "STOP: $*" >&2
  echo "  The container '$app' was not removed and nothing in it was changed. Start it again with: docker start $app" >&2
  echo "  Free some space or name another folder, and run the same command again with KEEP_IN=<folder>." >&2
  exit 1
}

names="$(docker ps -a --format '{{.Names}}')" || stop "cannot list the containers."
grep -qxF -- "$app" <<< "$names" || exit 0

# A path that is a mount of its own outlives the container.
mounts="$(docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$app")" || stop "cannot read the mounts of '$app'."
mounted() { grep -qxF -- "$1" <<< "$mounts"; }

# Docker's own words for a path that is not in the container. Any other failure stops: it may have files behind it.
gone() { case "$1" in *"Could not find the file"*|*"No such container:path"*) return 0;; esac; return 1; }

# copy <path> <tar>: 0 copied, 2 no such path in the container.
copy() {
  local said
  if ! said="$(docker cp "$app:$1" - 2>&1 >"$2.part")"; then
    gone "$said" && return 2
    stop "could not copy $1 out of '$app' to $2: $said"
  fi
  whole "$2.part" || stop "the copy of $1 is not whole: it cannot be read back."
  mv "$2.part" "$2" || stop "could not write $2."
}
# An archive cut between two files still lists; only a whole one ends in two empty blocks.
whole() { tar -tf "$1" >/dev/null 2>&1 && [ "$(tail -c 1024 "$1" | tr -d '\0' | wc -c)" -eq 0 ]; }
holds_files() { tar -tf "$1" | grep -qv '/$'; }

mounted /workspaces && exit 0
said="$(docker cp "$app:/workspaces" - 2>&1 >/dev/null)" || ! gone "$said" || exit 0       # not an older Lite
umask 077
mkdir -p "$(dirname "$folder")" && mkdir "$folder" || stop "cannot make the folder $folder."
folder="$(cd "$folder" && pwd)" || stop "cannot open the folder $folder."
# However it ends: no part of a copy stays, nor a folder with nothing in it.
trap 'rm -f "$folder"/*.part; rmdir "$folder" 2>/dev/null' EXIT
trap 'exit 1' INT TERM HUP
echo "'$app' is an older Lite that keeps files in itself: stopping it to copy them out before it is removed"
docker stop "$app" >/dev/null || stop "could not stop '$app'."
copy /workspaces "$folder/workspaces.tar" || stop "/workspaces was gone when '$app' had stopped."
mounted /var/lib/redis || copy /var/lib/redis "$folder/redis.tar"
if holds_files "$folder/workspaces.tar"; then
  echo "  ✓ agent workspaces (/workspaces): $folder/workspaces.tar"
else
  rm -f "$folder/workspaces.tar"
  echo "  no file in /workspaces"
fi
if [ -e "$folder/redis.tar" ]; then echo "  ✓ Redis store (/var/lib/redis):    $folder/redis.tar"; fi
[ -z "$(ls "$folder")" ] || echo "  Vexa 0.15 reads neither. They hold people's files and keys: keep the folder to yourself, and delete it when you need it no more."
exit 0
