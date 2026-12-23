#!/bin/sh
# STAND ONLY: inside the broker image (root, for the fake's port 443), /etc/hosts sends Google's two hosts to 127.0.0.2
set -e
D=/tmp/stand-run; rm -rf $D; mkdir -p $D/state
# refuse to run unless Google's hosts go to the fake and nothing can leave (stand.sh: --network none + --add-host)
for h in gmail.googleapis.com oauth2.googleapis.com; do
  python -c "import socket,sys;sys.exit(0 if socket.gethostbyname('$h')=='127.0.0.2' else 1)" || { echo "REFUSED: $h is not the fake"; exit 3; }
done
python -c "
import socket,sys
s=socket.socket(); s.settimeout(3)
try: s.connect(('8.8.8.8',443)); sys.exit(1)
except OSError: sys.exit(0)" || { echo "REFUSED: the container can reach the internet"; exit 3; }
python /stand/setup.py $D
. $D/broker.env
python /stand/fakes.py $D > $D/fakes.log 2>&1 &
for i in $(seq 1 50); do [ -f $D/fakes.ready ] && break; sleep 0.2; done
uvicorn credential_broker.main:app --host 127.0.0.1 --port 8100 --no-access-log > $D/broker.log 2>&1 &
for i in $(seq 1 50); do python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8100/health')" 2>/dev/null && break; sleep 0.3; done
python /stand/witness.py $D; rc=$?
echo "--- broker log (event names only)"; grep -o '"event": *"[a-z_]*"' $D/broker.log | sort | uniq -c || true
exit $rc
