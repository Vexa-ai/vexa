#!/bin/bash
# load.sh <db> BIG=<links on the largest hub>    the database must already hold the clean layout (the spike's schema.sql)
set -euo pipefail
db=$1; shift; BIG=100000; for kv in "$@"; do case $kv in BIG=*) BIG=${kv#BIG=};; esac; done
$PSQL -d "$db" -v BIG="$BIG" < gen.sql > /dev/null
echo "CHECKSUM BIG=$BIG $($PSQL -d "$db" -At < ../checksum.sql)"
