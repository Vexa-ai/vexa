#!/bin/bash
# load.sh <db> BG=<background nodes> RATE=<facts a second> DUR=<seconds>    the database must already hold the clean layout
# Loads the starting data and checks the schedule the spike is about to write. The checksum covers both.
set -euo pipefail
db=$1; shift; BG=50000; RATE=500; DUR=600; WRITERS=4
for kv in "$@"; do case $kv in BG=*) BG=${kv#BG=};; RATE=*) RATE=${kv#RATE=};; DUR=*) DUR=${kv#DUR=};; esac; done
$PSQL -d "$db" -v BG="$BG" < gen.sql > /dev/null
sched=$(${PY:-python3} schedule.py --rate "$RATE" --dur "$DUR" --writers "$WRITERS" | sha256sum | cut -d' ' -f1)
echo "CHECKSUM BG=$BG,RATE=$RATE,DUR=$DUR $($PSQL -d "$db" -At < ../checksum.sql),writers=$WRITERS,schedule_facts=$((RATE * DUR)),schedule_sha256=$sched"
