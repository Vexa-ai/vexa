#!/bin/bash
# load.sh <db> N=<people>    the database must already hold the clean layout (the spike's schema.sql)
set -euo pipefail
db=$1; shift; N=1000; for kv in "$@"; do case $kv in N=*) N=${kv#N=};; esac; done
$PSQL -d "$db" -v N="$N" < gen.sql > /dev/null
echo "CHECKSUM N=$N $($PSQL -d "$db" -At < ../checksum.sql)"
