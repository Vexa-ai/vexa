#!/bin/bash
# Load a fixture and verify it is the data it claims to be.
#   $FIXTURE load people a1_1000 N=1000        runs shared/stand/fixtures/people/load.sh, then compares its checksum line
# A fixture is shared/stand/fixtures/<name>/ with VERSION, README.md, a generator with a fixed seed, load.sh and CHECKSUM.
# load.sh <db> k=v...  loads the data and prints, as its last line:  CHECKSUM <key> <value>
# CHECKSUM holds one "<key> <value>" line per recorded size. A mismatch fails the spike: two runs must start from the same data.
# A size with no recorded line is loaded and reported UNVERIFIED; FIXTURE_RECORD=1 records it.
set -euo pipefail
FX=$(cd "$(dirname "$0")/../../shared/stand/fixtures" && pwd)   # the data sets stay there: deploy and the API stand load them too
[ "${1:-}" = load ] || { sed -n 2,8p "$0"; exit 2; }
name=$2; shift 2
D=$FX/$name
[ -x "$D/load.sh" ] || { echo "no fixture $name"; exit 2; }
ver=$(cat "$D/VERSION")
out=$( cd "$D" && ./load.sh "$@" ) || { echo "$out"; echo "fixture $name: load failed"; exit 1; }
line=$(echo "$out" | grep '^CHECKSUM ' | tail -1)
key=$(echo "$line" | cut -d' ' -f2); val=$(echo "$line" | cut -d' ' -f3-)
[ -n "$key" ] && [ -n "$val" ] || { echo "$out"; echo "fixture $name: no checksum line"; exit 1; }
want=$(grep "^$key " "$D/CHECKSUM" 2>/dev/null | cut -d' ' -f2- || true)
log=${RESULTS:-/tmp}/fixtures-${SPIKE:-manual}.txt
if [ -z "$want" ]; then
  if [ -n "${FIXTURE_RECORD:-}" ]; then echo "$key $val" >> "$D/CHECKSUM"; echo "fixture $name v$ver $key: RECORDED $val"
  else echo "fixture $name v$ver $key: UNVERIFIED (no recorded checksum) $val"; fi
elif [ "$want" = "$val" ]; then echo "fixture $name v$ver $key: verified"
else echo "fixture $name v$ver $key: MISMATCH"; echo "  recorded $want"; echo "  loaded   $val"; exit 1; fi
echo "$name v$ver $key $val" >> "$log"
