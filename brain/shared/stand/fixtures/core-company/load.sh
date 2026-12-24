#!/bin/bash
# load.sh <db>    the database must already hold the core (core/install.sh <db>)
set -euo pipefail
db=$1
cat fx.sql gen.sql | $PSQL -d "$db" > /dev/null
sum=$($PSQL -d "$db" -At -v M=1 < checksum.sql)
$PSQL -d "$db" < worker.sql > /dev/null           # W3: the core's worker identity, made after the checksum (not the fixture's data)
echo "CHECKSUM v1 $sum"
