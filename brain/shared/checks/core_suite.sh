#!/usr/bin/env bash
# shared/checks/core_suite.sh · every test that core/tests/runner/tests names on a throwaway PostgreSQL 17 of the stand. Needs Docker.
#   CHECK_ONLY="55 packages" shared/checks/core_suite.sh    only those folders or tests; never a pass (exit 3)
# The stand installs core/sql, loads the fixtures by their checksums and writes one row per test. Then gates/redrule judges the rows: a
# test listed in settings/red.json with its owner may fail until its row goes. The result is results/check.json.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
mkdir -p results .venv
if [ -z "${CHECK_HOLDS_LOCK:-}" ] && command -v flock >/dev/null; then
  exec 9>results/.check.lock
  flock -n 9 || { echo "another run is using results/ here; one at a time"; exit 1; }
fi
stands=core/tests/runner/root/results
if [ -d $stands ] && [ ! -L $stands ]; then echo "$stands is a folder, not the link to results/: remove it, the stand made it when run by itself"; exit 1; fi
ln -sfn ../../../../results core/tests/runner/root/results   # the stand writes there; made here, so a clone holds no link to a folder it lacks
rm -f results/CHECK.json results/check.json
core/tests/runner/root/stand/stand.sh run check 9>&-; rc=$?   # without the lock: the stand leaves a timer behind, which would hold it for two hours
rm -f core/tests/runner/root/spikes/check-core/result.json   # the stand's copy
[ -f results/CHECK.json ] || { echo "the run produced no result"; exit 1; }
cp results/CHECK.json results/check.json
shared/checks/gates/redrule judge results/check.json || exit 1
case "$(python3 -c "import json; print(json.load(open('results/check.json')).get('pass'))")" in
  True) exit $((rc != 0)) ;;
  None) echo "only the tests CHECK_ONLY names ran, and passed"; exit 3 ;;
  *)    exit 1 ;;
esac
