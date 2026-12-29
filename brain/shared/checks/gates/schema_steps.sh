#!/bin/bash
# shared/checks/gates/schema_steps.sh · fails when core/sql changed without a step, or its ledger (core/sql/steps/ledger) has a hole. No database, no docker.
# The rules are core/tests/loading/files.py's; a step is written by core/sql/steps/new-step.
S="$(cd "$(dirname "$0")/../../../core/sql" && pwd)"; o=$(grep -v -e '^#' -e '^[[:space:]]*$' "$S/order" | sort)   # order names every .sql but steps/ and first-operator.sql
f=$(cd "$S" && find . -name '*.sql' ! -path './steps/*' ! -path './first-operator.sql' | sed 's|^\./||' | sort)
[ "$o" = "$f" ] || { echo "FAIL core/sql: order and its .sql files differ: $(diff <(echo "$o") <(echo "$f") | grep '^[<>]' | head -6 | tr '\n' ' ')"; exit 1; }
exec python3 "$(dirname "$0")/../../../core/tests/loading/files.py"
