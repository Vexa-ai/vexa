#!/bin/bash
# core/install.sh <db>    kept for the callers that still name it: sql/create-database.sh makes the brain.
#   CORE_APP_PASSWORD       also sets core_app's password
#   BOOTSTRAP_FIXTURE=1     for tests: the tables and functions alone; the caller loads a fixture that brings the first records
set -euo pipefail
db=${1:?usage: FIRST_OPERATOR_EMAIL=<address> core/install.sh <db>}
make=$(dirname "$0")/sql/create-database.sh
if [ "${BOOTSTRAP_FIXTURE:-}" = 1 ]; then "$make" --tables "$db"; else "$make" "$db"; fi
# The password goes into a quoted SQL literal on standard input, never into psql's arguments: each quote is doubled, and with
# standard_conforming_strings on a backslash stands for itself.
q="'"
[ -z "${CORE_APP_PASSWORD:-}" ] || printf "SET standard_conforming_strings = on;\nALTER ROLE core_app PASSWORD '%s';\n" "${CORE_APP_PASSWORD//$q/$q$q}" | ${PSQL:-psql -X -q} -v ON_ERROR_STOP=1 -d "$db" > /dev/null
