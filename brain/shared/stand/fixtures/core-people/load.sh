#!/bin/bash
# load.sh <db> N=<people>    the database must already hold the core (core/install.sh <db>)
set -euo pipefail
db=$1; shift; N=1000; for kv in "$@"; do case $kv in N=*) N=${kv#N=};; esac; done
cat fx.sql gen.sql | $PSQL -d "$db" -v N="$N" > /dev/null
# the people's pages are most of the load: eight sessions, an eighth of the people each
P=8; pids=()
for ((w = 0; w < P; w++)); do
  $PSQL -d "$db" -v FIRST=$((w * N / P + 1)) -v LAST=$(((w + 1) * N / P)) < pages.sql > /dev/null & pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid"; done
$PSQL -d "$db" < rest.sql > /dev/null
echo "CHECKSUM N=$N $($PSQL -d "$db" -At -v M=97 < checksum.sql)"
