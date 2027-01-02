#!/bin/bash
# Does the image make a Brain, and does one come back from its copy?   shared/deploy/proofs/imagecheck.sh     (needs Docker; `checks/check release` runs it)
#
#   1. the image is made from this tree, and an empty PostgreSQL 17 is put beside it
#   2. `start database` makes the Brain. A second time it finds nothing to do and changes nothing
#   3. the API runs with the fewest rights, and `verify` finds nothing wrong
#   4. `run/restore` says of a copy of it that it came back whole, and says no of three that did not: one cut short, one in which the report finds a fault,
#      and one in which what the database makes from the rest differs. It leaves no container behind
#
# The containers have a network of their own without a way out. All of it is called brain-trial-imagecheck-<mark> and something behind it (`boxes`). Everything
# is removed at the end, and after 30 minutes in any case.
set -euo pipefail
cd "$(dirname "$0")/../../.."
boxes=shared/deploy/proofs/boxes
name=$("$boxes" new imagecheck)
image=$name:tried
postgres=$(sed -n 's/^POSTGRES_IMAGE=//p' shared/deploy/compose/images.env)
say() { echo "imagecheck: $*"; }
fail() { say "FAIL $*"; docker logs --tail 20 "$name-api" 2>/dev/null | sed 's/^/  api: /'; exit 1; }

folder=$(mktemp -d)
guard=$("$boxes" clear-in 1800 "$name")
clean() { if "$boxes" clear "$name"; then kill -- "-$guard" 2>/dev/null || true; fi; rm -rf "$folder"; }
trap clean EXIT

# in_image <file of settings> <command>...   one at a time: they have one name
in_image() {
  local settings=$1; shift
  docker run --rm -i --name "$name-run" --network "container:$name-pg" --user "$(id -u):$(id -g)" --cpus 1 --memory 512m --env-file "$settings" \
    -v "$folder:/keys" --entrypoint "$1" "$image" "${@:2}"
}
everything() { docker exec "$name-pg" pg_dump -U postgres -d brain | grep -vE '^\\(un)?restrict ' | sha256sum; }

# By the last line of the ledger a Brain says at which step it is. With noughts there it names none, and no later version could go on from it
grep -v '^#' core/sql/create/upgrades/ledger | tail -1 | grep -qF " $(core/sql/create/create --hash) " || fail "the last line of the ledger does not name these files: write the answer of core/sql/create/create --hash there"

docker build -q --memory 2g -f shared/deploy/images/Dockerfile --build-arg BRAIN_BUILD="$name" -t "$image" . >"$folder/build" 2>&1 || { cat "$folder/build"; fail "the image is not made"; }

umask 077
od -An -tx1 -N32 /dev/urandom | tr -d ' \n' > "$folder/password"
docker run -d --name "$name-pg" --network none --cpus 1 --memory 1g -v "$folder/password:/password:ro" -v "$name-data:/var/lib/postgresql/data" \
  -e POSTGRES_PASSWORD_FILE=/password -e POSTGRES_DB=brain "$postgres" >/dev/null
# over TCP: while it is being made, the server answers on its socket alone
for try in $(seq 60); do
  docker exec "$name-pg" pg_isready -q -h 127.0.0.1 -U postgres -d brain && break
  [ "$try" != 60 ] || fail "PostgreSQL does not start"
  sleep 1
done

: > "$folder/none"
printf 'host=127.0.0.1 dbname=brain user=postgres password=%s\n' "$(cat "$folder/password")" \
  | in_image "$folder/none" /app/shared/deploy/run/new-keys --into /keys || fail "no keys"
brain=$folder/brain admin=$folder/brain-admin
{ echo "MIGRATE_DSN=$(cat "$admin/owner.dsn")"; echo "BRAIN_DSN=$(cat "$brain/app.dsn")"; echo "VERIFY_DSN=$(cat "$brain/verify.dsn")"
  echo "FIRST_KEEPER_EMAIL=keeper@example.test"; } > "$folder/owner"
{ echo "BRAIN_DSN=$(cat "$brain/app.dsn")"; echo "PANEL_ORIGIN=https://brain.example.test"; echo "BRAIN_LISTEN_ON=127.0.0.1"; echo "BRAIN_ENCRYPTING_KEY=/keys/encrypting.key"
  echo "BRAIN_SIGNING_KEY=/keys/signing.key"; echo "BRAIN_MACHINE_PUBKEY=/keys/machine.pub"; } > "$folder/api"
{ echo "VERIFY_DSN=$(cat "$brain/verify.dsn")"; echo "BRAIN_API=http://127.0.0.1:8080"; } > "$folder/verify"

in_image "$folder/owner" /app/shared/deploy/run/start database || fail "the database is not made"
before=$(everything)
in_image "$folder/owner" /app/shared/deploy/run/start database || fail "a second start is refused"
[ "$(everything)" = "$before" ] || fail "a second start changed the database"

docker run -d --name "$name-api" --network "container:$name-pg" --user "$(id -u):$(id -g)" --cpus 1 --memory 512m --env-file "$folder/api" \
  -v "$brain:/keys:ro" "$image" api >/dev/null
for try in $(seq 30); do
  in_image "$folder/verify" /app/shared/deploy/run/verify > "$folder/said" 2>&1 && break
  [ "$try" != 30 ] || { cat "$folder/said"; fail "the API is not ready, or something is wrong in a Brain just made"; }
  sleep 2
done
cat "$folder/said"
docker rm -f "$name-api" >/dev/null

in_the_brain() { docker exec "$name-pg" psql -q -v ON_ERROR_STOP=1 -U postgres -d brain -c "$1" || fail "the made-up fault cannot be made"; }
copied() { docker exec "$name-pg" pg_dump -Fc -U postgres -d brain > "$folder/copy" || fail "no copy is made"; }
# restored <what this copy is> <how restore must end: 0 or 1> <what it must say>
restored() {
  local what=$1 wanted=$2 words=$3 ended=0 its left
  BRAIN_IMAGE=$image RESTORE_SECONDS=600 shared/deploy/run/restore "$folder/copy" > "$folder/said" 2>&1 || ended=$?
  { [ "$ended" = "$wanted" ] && grep -qF "$words" "$folder/said"; } || { cat "$folder/said"; fail "$what: restore ended with $ended and should with $wanted, saying «$words»"; }
  its=$(sed -n 's/^restore: its boxes are called //p' "$folder/said")
  left=$("$boxes" left "$its") || fail "$what: what restore left behind cannot be seen"
  [ -z "$left" ] || fail "$what: restore left behind: $left"
  say "$what: restore says so"
}

copied
restored "a whole copy" 0 "it came back whole"
size=$(wc -c < "$folder/copy"); head -c $((size / 2)) "$folder/copy" > "$folder/half"; mv "$folder/half" "$folder/copy"
restored "a copy cut short" 1 "pg_restore: error"

# replica: past the guards, as only a fault of ours or of the disk would write
in_the_brain "SET session_replication_role = replica; INSERT INTO fact (node, source, by, body) SELECT core_all_group(), 'core', core_all_group(), jsonb_build_object('key', 'lost', 'within', gen_random_uuid())"
copied
restored "a name that leads nowhere" 1 "names_that_lead_nowhere is 1"
in_the_brain "SET session_replication_role = replica; DELETE FROM fact WHERE source = 'core' AND body->>'key' = 'lost'; UPDATE node SET holders = holders || gen_random_uuid() WHERE id = core_all_group()"
copied
restored "a Node found where it does not stand" 1 "holders  1"
say "PASS"
