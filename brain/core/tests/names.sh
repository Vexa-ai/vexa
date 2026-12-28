#!/bin/sh
# Runs names.py on a Docker host: a base loaded by sql/order in Postgres 17 (tmpfs, no network), its catalog read, the brain image's Python 3.12.
#   sh brain/core/tests/names.sh <brain folder> [image]      everything it starts carries the label vexa.stack=names and is removed after
set -u
B=$(cd "$1" && pwd); I=${2:-vexaai/vexa-brain:089ca5da32c47922ef89ee5c62795d10712d9556}; N=names-$$; C=/tmp/$N.catalog
docker run -d --name $N --label vexa.stack=names --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust \
  -v "$B/core/sql":/sql:ro postgres:17 >/dev/null || exit 2
trap 'docker rm -f $N >/dev/null 2>&1; rm -f $C /tmp/$N.load' EXIT
for i in $(seq 1 25); do docker exec $N pg_isready -U postgres -q 2>/dev/null && break; sleep 1; done
docker exec $N psql -U postgres -qc "CREATE DATABASE t" >/dev/null
docker exec -e PSQL="psql -X -q -U postgres" -w /sql $N bash ./create-database.sh --tables t >/tmp/$N.load 2>&1 || { tail -5 /tmp/$N.load; exit 2; }
docker exec -i $N psql -X -U postgres -d t -At -F'|' >$C <<'SQL' || exit 2
SELECT 'P', p.proname, p.pronargs, p.pronargdefaults, p.provariadic <> 0,
       EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgfoid = p.oid) OR EXISTS (SELECT 1 FROM pg_event_trigger e WHERE e.evtfoid = p.oid)
  FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind IN ('f', 'p')
   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e');
SELECT 'C', c.relname, a.attname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
 WHERE c.relnamespace IN ('public'::regnamespace, 'pg_catalog'::regnamespace) AND c.relkind IN ('r', 'v', 'm', 'p', 'f');
SELECT DISTINCT 'O', proname FROM pg_proc UNION SELECT 'O', typname FROM pg_type UNION SELECT 'O', word FROM pg_get_keywords()
 UNION SELECT 'O', relname FROM pg_class UNION SELECT 'O', rolname FROM pg_roles UNION SELECT 'O', nspname FROM pg_namespace;
SQL
docker run --rm --label vexa.stack=names --network none -v "$B":/brain:ro -v $C:/catalog:ro --entrypoint python3 "$I" -B /brain/core/tests/names.py /brain /catalog
