#!/bin/bash
# load.sh <db> N=<people> COH=<people per cohort> GP=<pages per group>
set -euo pipefail
db=$1; shift; N=10000; COH=50; GP=200
for kv in "$@"; do case $kv in N=*) N=${kv#N=};; COH=*) COH=${kv#COH=};; GP=*) GP=${kv#GP=};; esac; done
$PSQL -d "$db" -v N="$N" -v COH="$COH" -v GP="$GP" < gen.sql > /dev/null
echo "CHECKSUM N=$N,COH=$COH,GP=$GP $($PSQL -d "$db" -At < ../checksum.sql)"
