#!/bin/bash
# load.sh <db> N=<people> COH=<people per cohort> GP=<pages per group>    the database must already hold the core (core/install.sh <db>)
# core-people's generator (unchanged, read from ../core-people), then this fixture's ext.sql.
set -euo pipefail
db=$1; shift; N=10000; COH=50; GP=200
for kv in "$@"; do case $kv in N=*) N=${kv#N=};; COH=*) COH=${kv#COH=};; GP=*) GP=${kv#GP=};; esac; done
cat ../core-people/fx.sql ../core-people/gen.sql ext.sql | $PSQL -d "$db" -v N="$N" -v COH="$COH" -v GP="$GP" > /dev/null
echo "CHECKSUM N=$N,COH=$COH,GP=$GP $($PSQL -d "$db" -At -v M=97 < checksum.sql)"
