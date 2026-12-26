#!/bin/bash
# load.sh <path to the spike's test.py> set=<a9 | a9b-1 | a9b-2>
# Nothing goes into a database. It reads the statements the test is about to try straight from the test's source, and fails unless they are
# exactly this fixture's list for that set: same order, same statement, same caller, same expected outcome.
set -euo pipefail
t=$1; shift; set_=a9; for kv in "$@"; do case $kv in set=*) set_=${kv#set=};; esac; done
case $set_ in a9) br="";; a9b-1) br="--set SPLIT=0";; a9b-2) br="--set SPLIT=1";; *) echo "hostile: no set $set_"; exit 2;; esac
[ -f "$set_.jsonl" ] || { echo "hostile: no file $set_.jsonl"; exit 2; }
${PY:-python3} ../cases.py "$t" --fns hostile:h,rightful:r $br --roles O=outsider,V=owner,MATE=teammate,None=no-caller | diff - "$set_.jsonl" > /dev/null \
  || { echo "hostile: $t does not try the fixture's list $set_.jsonl (a statement was added, removed or changed: that is a new fixture version)"; exit 1; }
echo "CHECKSUM set=$set_ hostile=$(grep -c '"kind": "hostile"' "$set_.jsonl"),rightful=$(grep -c '"kind": "rightful"' "$set_.jsonl"),sha256=$(sha256sum "$set_.jsonl" | cut -d' ' -f1)"
