#!/bin/bash
# stand/go.sh <spike>... : run spikes detached (survives a dropped ssh); output in results/run-<spike>.out
cd "$(dirname "$0")/.."; mkdir -p results
for s in "$@"; do setsid nohup stand/stand.sh run "$s" > "results/run-$s.out" 2>&1 < /dev/null & done
sleep 1; echo started "$@"
