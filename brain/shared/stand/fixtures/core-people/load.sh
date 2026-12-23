#!/bin/bash
# load.sh <db> N=<people>    the database must already hold the core (core/install.sh <db>)
set -euo pipefail
db=$1; shift; N=1000; for kv in "$@"; do case $kv in N=*) N=${kv#N=};; esac; done
cat fx.sql gen.sql | $PSQL -d "$db" -v N="$N" > /dev/null
echo "CHECKSUM N=$N $($PSQL -d "$db" -At -v M=97 < checksum.sql)"
