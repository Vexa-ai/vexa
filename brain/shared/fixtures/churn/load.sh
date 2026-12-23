#!/bin/bash
# load.sh <out file> [seed=..] [nodes=..] [ops=..]    writes the sequence to a file (nothing goes into a database)
set -euo pipefail
out=$1; shift; seed=20261120; nodes=2000; ops=10000
for kv in "$@"; do case $kv in seed=*) seed=${kv#seed=};; nodes=*) nodes=${kv#nodes=};; ops=*) ops=${kv#ops=};; esac; done
${PY:-python3} gen.py --seed "$seed" --nodes "$nodes" --ops "$ops" > "$out"
echo "CHECKSUM seed=$seed,nodes=$nodes,ops=$ops lines=$(wc -l < "$out" | tr -d ' '),sha256=$(sha256sum "$out" | cut -d' ' -f1)"
