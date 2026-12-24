#!/bin/bash
# core/install.sh <db>    load core/sql/*.sql, in order, into an existing empty database, then name the first operator (core/bootstrap.sql).
# Uses $PSQL (a psql command line that connects as a superuser, e.g. the stand's, or as a role that is not one and holds
# CREATEROLE, CREATEDB and BYPASSRLS and owns <db>: core/sql/01-roles.sql; spikes/o3-managed-pg). Optional: CORE_APP_PASSWORD sets core_app's password.
# Required: FIRST_OPERATOR_EMAIL=<address>: the install makes the first operator (a new person id), "all" and the operator's group
#   with the operator its creator and first member, and records the address as the core setting operator_email; nothing else.
#   Refuses without it. Prints the operator's id.
# STAND/TESTS ONLY: BOOTSTRAP_FIXTURE=1 instead: no first operator; the caller loads a fixture that brings "all" and its admin
#   (shared/stand/fixtures/core-company: its `root`). Never in production.
set -euo pipefail
db=${1:?usage: FIRST_OPERATOR_EMAIL=<address> core/install.sh <db>}
D=$(cd "$(dirname "$0")" && pwd)
EMAIL='^[A-Za-z0-9.!#$%&*+/=?^_`{|}~'"'"'-]{1,64}@[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$'
if [ "${BOOTSTRAP_FIXTURE:-}" != 1 ]; then
  [ -n "${FIRST_OPERATOR_EMAIL:-}" ] || { echo "core/install.sh: REFUSED: FIRST_OPERATOR_EMAIL (the first operator's address) is required" >&2; exit 1; }
  [[ ${#FIRST_OPERATOR_EMAIL} -le 254 && "$FIRST_OPERATOR_EMAIL" =~ $EMAIL ]] || { echo "core/install.sh: REFUSED: FIRST_OPERATOR_EMAIL is not one address" >&2; exit 1; }
fi
for f in "$D"/sql/[0-9]*.sql; do
  [ -f "$f" ] || continue
  $PSQL -d "$db" < "$f" > /dev/null || { echo "core/install.sh: failed in $(basename "$f")" >&2; exit 1; }
done
if [ -n "${CORE_APP_PASSWORD:-}" ]; then
  printf "ALTER ROLE core_app PASSWORD '%s';\n" "$CORE_APP_PASSWORD" | $PSQL -d "$db" > /dev/null
fi
if [ "${BOOTSTRAP_FIXTURE:-}" = 1 ]; then
  echo "core installed in $db: $(ls "$D"/sql/[0-9]*.sql | wc -l | tr -d ' ') files; no first operator (STAND ONLY: a fixture brings «all» and its admin)"
else
  op=$($PSQL -d "$db" -v email="$FIRST_OPERATOR_EMAIL" < "$D/bootstrap.sql" | sed -n 's/^operator //p') || { echo "core/install.sh: failed in bootstrap.sql" >&2; exit 1; }
  [ -n "$op" ] || { echo "core/install.sh: failed in bootstrap.sql" >&2; exit 1; }
  echo "core installed in $db: $(ls "$D"/sql/[0-9]*.sql | wc -l | tr -d ' ') files; first operator $op ($FIRST_OPERATOR_EMAIL)"
fi
