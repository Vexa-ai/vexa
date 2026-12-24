#!/usr/bin/env bash
# Copy what only an older Lite container holds out of it, before the container is removed.
#
#   keep-old-files.sh <container>        the Makefile's `up` and `down` run it just before `docker rm -f`
#
# Up to 0.14 Lite kept the agent's workspaces in /workspaces and Valkey's store in /var/lib/redis, both inside
# the container and in no volume: removing the container deletes them for good. 1.0 has no /workspaces, so a
# container without one is left alone. The container is stopped first, so that nothing is copied half-written.
#
# The copies are tar files (owners, modes and links stay as they were) in a new folder that only you can open:
# KEEP_IN, or ~/vexa-lite-files-<UTC time>. Exit 1, with the container still there, when a copy fails.
set -uo pipefail
app="${1:?usage: keep-old-files.sh <container>}"
folder="${KEEP_IN:-$HOME/vexa-lite-files-$(date -u +%Y%m%dT%H%M%SZ)}"

stop() {
  echo "STOP: $*" >&2
  echo "  The container '$app' was not removed and nothing in it was changed. Start it again with: docker start $app" >&2
  echo "  Free some space or name another folder, and run the same command again with KEEP_IN=<folder>." >&2
  [ -z "${made:-}" ] || rmdir "$folder" 2>/dev/null
  exit 1
}

names="$(docker ps -a --format '{{.Names}}')" || stop "cannot list the containers."
grep -qxF -- "$app" <<< "$names" || exit 0

# A path that is a mount of its own outlives the container.
mounts="$(docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$app")" || stop "cannot read the mounts of '$app'."
mounted() { grep -qxF -- "$1" <<< "$mounts"; }

gone() { case "$1" in *"Could not find"*|*"No such container:path"*|*"no such file or directory"*) return 0;; esac; return 1; }

# copy <path> <tar>: 0 copied, 2 no such path in the container.
copy() {
  local said
  if ! said="$(docker cp "$app:$1" - 2>&1 >"$2.part")"; then
    rm -f "$2.part"
    gone "$said" && return 2
    stop "could not copy $1 out of '$app' to $2: $said"
  fi
  tar -tf "$2.part" >/dev/null 2>&1 || { rm -f "$2.part"; stop "the copy of $1 at $2 cannot be read back."; }
  mv "$2.part" "$2" || stop "could not write $2."
}
holds_files() { tar -tf "$1" | grep -qv '/$'; }

mounted /workspaces && exit 0
said="$(docker cp "$app:/workspaces" - 2>&1 >/dev/null)" || ! gone "$said" || exit 0       # not an older Lite
umask 077
made=""; [ -d "$folder" ] || made=1
mkdir -p "$folder" || stop "cannot make the folder $folder."
[ ! -e "$folder/workspaces.tar" ] && [ ! -e "$folder/redis.tar" ] || stop "$folder already holds a copy."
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
if [ -e "$folder/redis.tar" ]; then echo "  ✓ Redis store (/var/lib/redis):    $folder/redis.tar"; else rmdir "$folder" 2>/dev/null; fi
[ ! -d "$folder" ] || echo "  Vexa 1.0 reads neither. They hold people's files and keys: keep the folder to yourself, and delete it when you need it no more."
exit 0
