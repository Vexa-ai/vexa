#!/bin/bash
# load.sh <path to the spike's test file> set=<a6 | a6-ext>
# Nothing goes into a database. It reads the cases the test is about to try straight from the test's source, and fails unless they are
# exactly this fixture's list for that set: same order, same statement, same caller, same expected outcome.
set -euo pipefail
t=$1; shift; set_=a6; for kv in "$@"; do case $kv in set=*) set_=${kv#set=};; esac; done
case $set_ in a6) fns="ref:w,C.refused:w,C.add:c";; a6-ext) fns="no:w,yes:w,C.refused:w,C.add:c";; *) echo "writes: no set $set_"; exit 2;; esac
${PY:-python3} ../cases.py "$t" --fns "$fns" | diff - "$set_.jsonl" > /dev/null \
  || { echo "writes: $t does not try the fixture's list $set_.jsonl (a case was added, removed or changed: that is a new fixture version)"; exit 1; }
echo "CHECKSUM set=$set_ refused=$(grep -c '"kind": "refused"' "$set_.jsonl"),accepted=$(grep -c '"kind": "accepted"' "$set_.jsonl"),checks=$(grep -c '"kind": "check"' "$set_.jsonl"),sha256=$(sha256sum "$set_.jsonl" | cut -d' ' -f1)"
