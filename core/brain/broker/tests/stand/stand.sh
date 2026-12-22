#!/bin/sh
# STAND ONLY: build this branch's broker image and run the witness with NO network: Google's two hosts are the fake
# on 127.0.0.2 inside the container, so nothing can reach real Google; run.sh refuses to start otherwise. Run from this directory's
# parent's parent (the credential-broker dir) on the build host.
set -e
docker build -q -t brain-broker-stand:dev .
exec docker run --rm --network none --user 0 \
  --add-host gmail.googleapis.com:127.0.0.2 --add-host oauth2.googleapis.com:127.0.0.2 \
  --cpus 2 --memory 1g -v "$PWD/tests/stand:/stand:ro" --entrypoint sh brain-broker-stand:dev /stand/run.sh
