#!/bin/bash
# What Docker Hub holds for one tag, read without signing in. Writes nothing there.
#
#   registry.sh absent <image> <tag>
#       ends well only when the repository is public and has no such tag, or cannot be seen: the first push makes it
#   registry.sh published <image> <tag> <config digest> <commit> <source>
#       ends well only when the tag is this image, byte for byte, for linux/amd64 and with these labels; prints its digest
#
# An answer that says neither yes nor no is an error. REGISTRY, AUTH and HUB are other addresses, for a trial.
set -euo pipefail
REGISTRY="${REGISTRY:-https://registry-1.docker.io}" AUTH="${AUTH:-https://auth.docker.io}" HUB="${HUB:-https://hub.docker.com}"
die() { echo "::error title=registry::$*" >&2; exit 1; }
[ $# -ge 3 ] || die "usage: registry.sh absent|published <image> <tag> ..."
what="$1" image="$2" tag="$3"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
# get <file> <address> [curl option...]: the answer's status; a rate limit or a network fault is waited out
get() {
  local out="$1" url="$2" wait code; shift 2
  for wait in 15 30 60 ""; do
    code="$(curl -sL --max-time 60 -o "$out" -D "$out.head" -w '%{http_code}' "$@" "$url")" || code=000
    case "$code" in 000|429|5??) [ -z "$wait" ] || { sleep "${WAIT:-$wait}"; continue; } ;; esac
    break
  done
  echo "$code"
}
token() { [ "$(get "$tmp/token" "$AUTH/token?service=registry.docker.io&scope=repository:$image:pull")" = 200 ] || die "no token to read $image"; jq -er .token "$tmp/token"; }
manifest() {
  get "$tmp/manifest" "$REGISTRY/v2/$image/manifests/$tag" -H "Authorization: Bearer $token" \
    -H 'Accept: application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json'
}
sum() { sha256sum "$1" | cut -d' ' -f1; }

seen="$(get "$tmp/repository" "$HUB/v2/repositories/$image/")"
if [ "$what" = absent ] && [ "$seen" = 404 ]; then
  echo "✓ $image does not exist yet, or is private"; exit 0
fi
for wait in 10 20 40; do   # a repository that the push just made may take a moment to show
  [ "$what" = published ] && [ "$seen" = 404 ] || break
  sleep "${WAIT:-$wait}"; seen="$(get "$tmp/repository" "$HUB/v2/repositories/$image/")"
done
[ "$seen" != 404 ] || die "$image does not exist, or is not public"
[ "$seen" = 200 ] || die "$image: Docker Hub answered $seen"
[ "$(jq -r .is_private "$tmp/repository")" = false ] || die "$image is not public"
token="$(token)"
code="$(manifest)"

case "$what" in
  absent)
    [ "$code" != 200 ] || die "$image:$tag exists already; it is never written again. Take a new tag."
    [ "$code" = 404 ] || die "$image:$tag: the registry answered $code"
    echo "✓ $image is public and has no tag $tag" ;;
  published)
    [ $# = 6 ] || die "usage: registry.sh published <image> <tag> <config digest> <commit> <source>"
    [ "$code" = 200 ] || die "$image:$tag: the registry answered $code"
    digest="sha256:$(sum "$tmp/manifest")"
    named="$(tr -d '\r' < "$tmp/manifest.head" | awk 'tolower($1) == "docker-content-digest:" { d = $2 } END { print d }')"
    [ "$named" = "$digest" ] || die "the registry names $named, the bytes are $digest"
    config="$(jq -r '.config.digest // "none: a list of images"' "$tmp/manifest")"
    [ "$config" = "$4" ] || die "the tag's configuration is $config, not $4"
    [ "$(get "$tmp/config" "$REGISTRY/v2/$image/blobs/$config" -H "Authorization: Bearer $token")" = 200 ] || die "the configuration cannot be read"
    [ "sha256:$(sum "$tmp/config")" = "$config" ] || die "the configuration's bytes do not match its digest"
    jq -e --arg r "$5" --arg s "$6" --arg v "$tag" '.os == "linux" and .architecture == "amd64" and (.config.Labels
      | .["org.opencontainers.image.revision"] == $r and .["org.opencontainers.image.source"] == $s
      and .["org.opencontainers.image.version"] == $v)' "$tmp/config" > /dev/null || die "the platform or a label is not as made"
    echo "✓ published: $image:$tag@$digest"
    echo "  configuration $config, commit $5" ;;
  *) die "absent or published, not $what" ;;
esac
