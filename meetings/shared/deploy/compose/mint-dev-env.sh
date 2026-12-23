#!/usr/bin/env bash
# mint-dev-env.sh — seed meetings/shared/deploy/compose/.env from .env.example and MINT every secret the stack
# refuses to run without. Since 0.12.27 the services refuse to boot on an empty or published
# placeholder for these keys (config.v1 `forbidden_values`), compose itself requires NEXTAUTH_SECRET; a fresh checkout therefore needs real values
# before `docker compose up`. `make up` / `make all` / `make dev`, CI's value leg and
# release-candidate call this instead of a bare `cp` — it never overwrites an existing non-empty
# value, except one this repository once shipped as a default (NEXTAUTH_SECRET, the dispatch signing
# key, the storage root pair, ADMIN_TOKEN).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${1:-$here/.env}"
[ -f "$env_file" ] || cp "$here/.env.example" "$env_file"
mint() { openssl rand -hex 32; }
# A published default is no secret: NEXTAUTH_SECRET holding one this repository once shipped is
# minted afresh like an empty one.
if grep -qE "^NEXTAUTH_SECRET=\s*(dev-nextauth-secret|vexa-dev-nextauth-secret|vexa-dev-secret)\s*$" "$env_file"; then
  sed -i.bak "s|^NEXTAUTH_SECRET=.*|NEXTAUTH_SECRET=|" "$env_file" && rm -f "$env_file.bak"
  echo "replacing NEXTAUTH_SECRET (a published default)"
fi
# The same for the dispatch signing key's old default. Nothing verifies its tokens yet, so a new value
# changes nothing a running stack depends on.
if grep -qE "^VEXA_DISPATCH_SIGNING_KEY=\s*dev-dispatch-signing-key\s*$" "$env_file"; then
  sed -i.bak "s|^VEXA_DISPATCH_SIGNING_KEY=.*|VEXA_DISPATCH_SIGNING_KEY=|" "$env_file" && rm -f "$env_file.bak"
  echo "replacing VEXA_DISPATCH_SIGNING_KEY (a published default)"
fi
# The storage root pair (the `storage` service's root key, meeting-api's MINIO_*). The pair this file
# and compose used to default to is published: an install that ran with it gets a new pair, and the old
# one is kept as LEGACY_MINIO_* for `make migrate-storage` from an older MinIO that still uses it. The
# storage service takes its root key from its environment, so the next `up` restarts it with the new
# pair over the same volume. A value already set and not published is kept; values are never printed.
storage_published() {
  case "$1" in ""|vexa-access-key|vexa-secret-key|minioadmin|changeme|change-me|CHANGE-ME|default|secret|password) return 0;; esac
  return 1
}
env_value() { grep -E "^$1=" "$env_file" | head -1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//'; }
for key in MINIO_ACCESS_KEY MINIO_SECRET_KEY; do
  if grep -qE "^${key}=" "$env_file"; then old="$(env_value "$key")"
  elif [ "$key" = MINIO_ACCESS_KEY ]; then old=vexa-access-key       # compose's old fallback
  else old=vexa-secret-key; fi
  storage_published "$old" || { echo "kept ${key}"; continue; }
  if [ -n "$old" ] && ! grep -qE "^LEGACY_${key}=" "$env_file"; then
    printf 'LEGACY_%s=%s\n' "$key" "$old" >> "$env_file"
  fi
  if [ "$key" = MINIO_ACCESS_KEY ]; then v="vexa-$(openssl rand -hex 12)"; else v="$(mint)"; fi
  if grep -qE "^${key}=" "$env_file"; then
    sed -i.bak "s|^${key}=.*|${key}=${v}|" "$env_file" && rm -f "$env_file.bak"
  else
    echo "${key}=${v}" >> "$env_file"
  fi
  if [ -n "$old" ]; then echo "replacing ${key} (a published default)"; else echo "minted ${key}"; fi
done
# The admin key: admin-api's ADMIN_API_TOKEN and the key meeting-api
# derives the MeetingToken key from all come from ADMIN_TOKEN. It mints an API key for any user, and
# .env.example shipped it as `dev-admin-token`. An unset value, that one, or any other value this
# repository ever published for the key (the services refuse the same list at boot: config.v1
# forbidden_values, fact admin-token-placeholders) gets a minted one; a value already set and not
# published is kept. Nothing keeps the old value: it is published, so nothing needs it to migrate.
# Values are never printed.
admin_published() {
  case "$1" in ""|vexa-internal-secret|lite-internal-secret|changeme|change-me|CHANGE-ME|default|secret|dev-admin-token|CHANGE_ME|ci-admin-token|gate-admin-token|test-admin-token|test-admin-token-t3|vexa-admin-token|vexa-admin-token-2024|token|strong-random-token|your-secret|your-secret-token|your-secret-admin-token|your-secure-admin-token|your-admin-token|your-admin-api-token|your_admin_api_token|your_admin_api_key|your_admin_api_key_here|YOUR_ADMIN_KEY|YOUR_ADMIN_API_KEY|YOUR_ADMIN_TOKEN_FROM_DOTENV|admin-secret|admin-key|test-admin-key) return 0;; esac
  return 1
}
# The three keys with one use each (MEETING_TOKEN_SECRET, BOT_REDIS_PASSWORD_SECRET,
# RUNTIME_CALLBACK_SECRET), where empty: an .env that already ran a release gets the value that release
# used, read here before anything below is minted, so that running bots keep working; a new one gets a
# value of its own for each.
fill_key() {  # fill_key <KEY> <the value earlier releases used, or nothing>
  if [ -n "$(env_value "$1" || true)" ]; then echo "kept $1"; return; fi
  local value="$2" what="set $1 to the value earlier releases used"
  if [ -z "$value" ]; then value="$(mint)"; what="minted $1"; fi
  if grep -qE "^$1=" "$env_file"; then
    awk -v key="$1" 'BEGIN { getline value < "/dev/stdin" } index($0, key "=") == 1 { print key "=" value; next } { print }' \
      "$env_file" <<< "$value" > "$env_file.new"
    cat "$env_file.new" > "$env_file"; rm -f "$env_file.new"
  else
    printf '%s=%s\n' "$1" "$value" >> "$env_file"
  fi
  echo "$what"
}
used_admin="$(env_value ADMIN_TOKEN || true)"
if admin_published "$used_admin"; then used_admin=""; fi
fill_key MEETING_TOKEN_SECRET "$used_admin"
fill_key BOT_REDIS_PASSWORD_SECRET "$used_admin"
fill_key RUNTIME_CALLBACK_SECRET "$(env_value RUNTIME_API_TOKEN || true)"
if grep -qE "^ADMIN_TOKEN=" "$env_file"; then old="$(env_value ADMIN_TOKEN)"; else old=""; fi
if admin_published "$old"; then
  v="$(mint)"
  if grep -qE "^ADMIN_TOKEN=" "$env_file"; then
    sed -i.bak "s|^ADMIN_TOKEN=.*|ADMIN_TOKEN=${v}|" "$env_file" && rm -f "$env_file.bak"
  else
    echo "ADMIN_TOKEN=${v}" >> "$env_file"
  fi
  if [ -n "$old" ]; then echo "replacing ADMIN_TOKEN (a published default)"; else echo "minted ADMIN_TOKEN"; fi
else
  echo "kept ADMIN_TOKEN"
fi
# The session store's own access key (ADR-0048): storage-init scopes it to the vexa-sessions bucket.
if ! grep -qE "^VEXA_SESSIONS_S3_ACCESS_KEY=.+" "$env_file"; then
  v="vexa-sessions-$(openssl rand -hex 12)"
  if grep -qE "^VEXA_SESSIONS_S3_ACCESS_KEY=" "$env_file"; then
    sed -i.bak "s|^VEXA_SESSIONS_S3_ACCESS_KEY=.*|VEXA_SESSIONS_S3_ACCESS_KEY=${v}|" "$env_file" && rm -f "$env_file.bak"
  else
    echo "VEXA_SESSIONS_S3_ACCESS_KEY=${v}" >> "$env_file"
  fi
  echo "minted VEXA_SESSIONS_S3_ACCESS_KEY"
else
  echo "kept VEXA_SESSIONS_S3_ACCESS_KEY"
fi
# admin-api's own photos key: storage-init scopes it to person-photos/ in the recordings bucket.
if ! grep -qE "^VEXA_PHOTOS_S3_ACCESS_KEY=.+" "$env_file"; then
  v="vexa-photos-$(openssl rand -hex 12)"
  if grep -qE "^VEXA_PHOTOS_S3_ACCESS_KEY=" "$env_file"; then
    sed -i.bak "s|^VEXA_PHOTOS_S3_ACCESS_KEY=.*|VEXA_PHOTOS_S3_ACCESS_KEY=${v}|" "$env_file" && rm -f "$env_file.bak"
  else
    echo "VEXA_PHOTOS_S3_ACCESS_KEY=${v}" >> "$env_file"
  fi
  echo "minted VEXA_PHOTOS_S3_ACCESS_KEY"
else
  echo "kept VEXA_PHOTOS_S3_ACCESS_KEY"
fi
for key in INTERNAL_API_SECRET RUNTIME_API_TOKEN DB_PASSWORD REDIS_PASSWORD VEXA_MCP_DELEGATION_SECRET VEXA_MODEL_PROXY_SECRET \
           VEXA_DISPATCH_SIGNING_KEY VEXA_FLOWS_API_KEY VEXA_FLOWS_SERVICE_KEY VEXA_FLOWS_TIMELINE_KEY VEXA_FLOWS_CRM_PUBLISH_KEY NEXTAUTH_SECRET \
           VEXA_SESSIONS_DB_PASSWORD VEXA_SESSIONS_S3_SECRET_KEY VEXA_PHOTOS_S3_SECRET_KEY; do
  if grep -qE "^${key}=\s*$" "$env_file"; then
    v="$(mint)"
    # portable in-place edit (GNU and BSD sed)
    sed -i.bak "s|^${key}=.*|${key}=${v}|" "$env_file" && rm -f "$env_file.bak"
    echo "minted ${key}"
  elif ! grep -qE "^${key}=" "$env_file"; then
    echo "${key}=$(mint)" >> "$env_file"; echo "appended ${key}"
  else
    echo "kept ${key}"
  fi
done
# The Docker socket's group: the runtime runs as uid 10001 and reaches the socket through it
# (group_add). On Linux it is the socket's own group (`docker`); a value an operator set to anything
# but the old default 0 is kept. Docker Desktop's socket belongs to group 0 inside its VM, and its
# host-side path says nothing about that, so elsewhere the value is left as it is.
docker_sock="${DOCKER_SOCK:-/var/run/docker.sock}"
if [ "$(uname -s)" = Linux ] && [ -S "$docker_sock" ]; then
  gid="$(stat -c %g "$docker_sock")"
  old="$(env_value DOCKER_GID || true)"   # absent: grep finds nothing
  if [ -z "$old" ] || [ "$old" = 0 ]; then
    if grep -qE "^DOCKER_GID=" "$env_file"; then
      sed -i.bak "s|^DOCKER_GID=.*|DOCKER_GID=${gid}|" "$env_file" && rm -f "$env_file.bak"
    else
      echo "DOCKER_GID=${gid}" >> "$env_file"
    fi
    echo "DOCKER_GID=${gid} (the group of ${docker_sock})"
  else
    echo "kept DOCKER_GID"
  fi
fi
