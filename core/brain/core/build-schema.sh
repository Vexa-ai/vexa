#!/bin/bash
# core/build-schema.sh    writes core/state.sql: core/sql/*.sql joined in order. The schema is the sum of what was promoted.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
out=$D/state.sql
{
  echo "-- State core: the data layer. GENERATED from core/sql by core/build-schema.sh; do not edit."
  echo "-- To install, run core/install.sh <db> (it loads the same files in the same order, as a superuser or a managed server's administrator: core/sql/01-roles.sql)."
  for f in "$D"/sql/[0-9]*.sql; do
    echo; echo "-- ============================================================ core/sql/$(basename "$f")"; cat "$f"
  done
} > "$out"
echo "wrote core/state.sql ($(wc -l < "$out" | tr -d ' ') lines)"
