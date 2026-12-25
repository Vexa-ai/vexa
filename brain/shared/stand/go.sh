#!/bin/bash
# stand/go.sh <spike>... : run spikes detached (survives a dropped ssh); output in results/run-<spike>.out
cd "$(dirname "$0")/.."; mkdir -p results
# the lock of shared/checks/check and core_suite.sh (they share results/): held by the spikes started here until they end
if command -v flock >/dev/null; then
  exec 9>results/.check.lock
  flock -n 9 || { echo "another run is using results/ here; one at a time"; exit 2; }
fi
for s in "$@"; do setsid nohup stand/stand.sh run "$s" > "results/run-$s.out" 2>&1 < /dev/null & done
sleep 1; echo started "$@"
