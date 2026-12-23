#!/usr/bin/env bash
# Prove the chart without a cluster: run every test_*.sh beside this file, all of them even when one fails.

set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

# The tests skip themselves without helm; a skipped test must not look like a passed one.
command -v helm >/dev/null 2>&1 || { echo "helm is not installed, so the chart cannot be tested" >&2; exit 1; }

failed=0
for test in "$HERE"/test_*.sh; do
  bash "$test" || failed=1
done
exit "$failed"
