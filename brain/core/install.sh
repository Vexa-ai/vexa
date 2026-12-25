#!/bin/bash
# core/install.sh <db>    sql/create-database.sh as the stand, the proofs and the load runs call it:
#   CORE_APP_PASSWORD       also sets core_app's password
#   BOOTSTRAP_FIXTURE=1     for tests: the tables and functions alone; the caller loads a fixture that brings the first records
set -euo pipefail
db=${1:?usage: FIRST_OPERATOR_EMAIL=<address> core/install.sh <db>}
make=$(dirname "$0")/sql/create-database.sh
if [ "${BOOTSTRAP_FIXTURE:-}" = 1 ]; then "$make" --tables "$db"; else "$make" "$db"; fi
[ -z "${CORE_APP_PASSWORD:-}" ] || printf "ALTER ROLE core_app PASSWORD '%s';\n" "$CORE_APP_PASSWORD" | ${PSQL:-psql -X -q} -v ON_ERROR_STOP=1 -d "$db" > /dev/null
