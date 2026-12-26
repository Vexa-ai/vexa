#!/bin/bash
# load.sh <db> M=<members of the big group>    the database must already hold the spike's schema.sql (clean layout plus the meter table)
set -euo pipefail
db=$1; shift; M=1000000; for kv in "$@"; do case $kv in M=*) M=${kv#M=};; esac; done
$PSQL -d "$db" -v M="$M" < gen.sql > /dev/null
echo "CHECKSUM M=$M $($PSQL -d "$db" -At < ../checksum.sql)"
