#!/bin/bash
# load.sh <db> D=<departments> M=<members per department>    the database must already hold the two-kind layout (member = 1, in = 5)
set -euo pipefail
db=$1; shift; D=8; M=12; for kv in "$@"; do case $kv in D=*) D=${kv#D=};; M=*) M=${kv#M=};; esac; done
$PSQL -d "$db" -v D="$D" -v M="$M" < gen.sql > /dev/null
echo "CHECKSUM D=$D,M=$M $($PSQL -d "$db" -At < ../checksum.sql)"
