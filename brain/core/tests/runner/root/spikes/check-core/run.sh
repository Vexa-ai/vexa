#!/bin/bash
# Run by shared/stand/stand.sh (through shared/checks/check). Runs every core/tests/NN_*.py in order, one line per test, then the summary.
# CHECK_ONLY="01 04" runs only those tests (the result is then marked partial and never a PASS).
set -u
REPO=$(cd -P "$(dirname "$0")/../../../../../.." && pwd -P)
export PYTHONPATH="$REPO/core/tests:$PYTHONPATH" CORE_APP_PASSWORD=spike
rm -f "$RESULTS"/check-*.json
t0=$(date +%s)
for t in "$REPO"/core/tests/[0-9][0-9]_*.py; do
  name=$(basename "$t" .py)
  if [ -n "${CHECK_ONLY:-}" ]; then case " $CHECK_ONLY " in *" ${name%%_*} "*) ;; *) continue;; esac; fi
  s=$(date +%s)
  echo "=== $name"
  ( cd "$REPO/core/tests" && $PY "$t" ) > "$RESULTS/check-$name.out" 2>&1; rc=$?
  tail -1 "$RESULTS/check-$name.out"
  [ $rc -eq 0 ] || { echo "--- $name failed (exit $rc); failing checks and the last lines of its output:"; grep '^FAIL' "$RESULTS/check-$name.out" | head -20; tail -5 "$RESULTS/check-$name.out"; }
  echo "$name $rc $(( $(date +%s) - s ))" >> "$RESULTS/check-times.txt.new"
done
mv -f "$RESULTS/check-times.txt.new" "$RESULTS/check-times.txt" 2>/dev/null
$PY "$REPO/core/tests/runner/collect.py" "$REPO" $(( $(date +%s) - t0 ))
