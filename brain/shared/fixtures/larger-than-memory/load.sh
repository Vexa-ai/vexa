#!/bin/bash
# load.sh <db> [N=<people>]    loads the `people` fixture at the size in limits.env and records the memory limits with it
set -euo pipefail
db=$1; shift; . ./limits.env
for kv in "$@"; do case $kv in N=*) N=${kv#N=};; esac; done
sb=$($PSQL -d "$db" -Atc "show shared_buffers")
[ "$sb" = "$SB" ] || { echo "larger-than-memory: shared_buffers is $sb, the fixture needs $SB (the spike's stand.env)"; exit 1; }
( cd ../people && $PSQL -d "$db" -v N="$N" < gen.sql > /dev/null )
echo "CHECKSUM N=$N,MEASURE_MEM=$MEASURE_MEM,SB=$SB $($PSQL -d "$db" -At < ../checksum.sql)"
