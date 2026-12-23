#!/usr/bin/env python3
"""Prepare and verify the S3 store meeting-api writes to during Compose bring-up.

Runs inside the meeting-api image, which already carries boto3. Safe to re-run. The steps lie in steps/,
one file each; this file is their order.

1. Resolve the endpoint meeting-api will use, the way meeting-api resolves it: S3_ENDPOINT, else
   MINIO_ENDPOINT (host:port) with MINIO_SECURE.
2. Ensure the bucket exists, then PUT, GET (compare bytes), and DELETE a unique probe under
   .vexa-storage-init/. Every endpoint must pass, including operator-managed S3 stores.
3. Authenticated bots configured against this storage (BOT_S3_ENDPOINT on the storage host, with
   BOT_S3_ACCESS_KEY / BOT_S3_SECRET_KEY / BOT_USERDATA_S3_PATH) -> create or update that scoped
   account, attach a bucket policy that makes it READ-ONLY on its own prefix, and prove the limit:
   its own prefix is listable and readable, writing or deleting there is denied, everything else in
   the bucket is denied. Every bot carries this pair, so no bot can change the stored session; a
   bot's rotated session reaches the store only through meeting-api (which writes with this
   storage's own pair and accepts only the session profile's files).
4. The session store (ADR-0048), when VEXA_SESSIONS_S3_ACCESS_KEY / _SECRET_KEY are set -> its own
   bucket (VEXA_SESSIONS_S3_BUCKET, default vexa-sessions; never the recordings bucket) and, on this
   storage, its own account with a bucket policy on that bucket alone; then prove it: read, write and
   delete in its bucket allowed, every read, list, write and delete in the recordings bucket denied.
   On an operator's own S3 the operator makes the bucket and key; only object I/O is proved.
5. People's photos (admin-api), when VEXA_PHOTOS_S3_ACCESS_KEY / _SECRET_KEY are set -> on this
   storage, admin-api's own account and a bucket-policy grant on the recordings bucket's
   ``person-photos/`` prefix alone (list, read, write, delete), then prove it: all four allowed in the
   prefix, and every read, list, write and delete elsewhere in the bucket (recordings/ included), the
   session store's bucket and the bot userdata prefix denied. Photos already stored there stay where
   they are. On an operator's own S3 the operator makes and scopes the key; I/O under the prefix is
   proved. versitygw holds ONE policy per bucket, so when the bots' userdata prefix lives in the same
   bucket both grants go into that one policy.

Exit codes: 0 ready - 1 the stack must not start (message says why).
"""
from __future__ import annotations

import json
import os
import sys
import time

from steps import accounts
from steps import endpoint as s3
from steps.buckets import check_readiness, ensure_bucket
from steps.endpoint import UPGRADE_DOC, endpoint_meeting_api_uses, hostport, say, wait_ready
from steps.photos import PHOTOS_PREFIX, check_photos_io, photos_key, photos_statements, prove_photos_scope
from steps.sessions import prepare_sessions
from steps.user_data import bots_account, prove_scope, userdata_policy


def main(argv: "list[str] | None" = None) -> int:
    storage_ep = os.getenv("STORAGE_ENDPOINT", "http://storage:9000").strip()
    if "--sessions-only" in (argv or []):
        # Vexa Lite: step 4 alone, against its bundled storage sidecar (ADR-0048).
        bucket = os.getenv("MINIO_BUCKET", os.getenv("RECORDING_BUCKET", "vexa"))
        return prepare_sessions(storage_ep, bucket)
    ep = endpoint_meeting_api_uses()
    access = os.getenv("S3_ACCESS_KEY") or os.getenv("MINIO_ACCESS_KEY", "")
    secret = os.getenv("S3_SECRET_KEY") or os.getenv("MINIO_SECRET_KEY", "")
    bucket = os.getenv("MINIO_BUCKET", os.getenv("RECORDING_BUCKET", "vexa"))
    if not check_readiness(ep, access, secret, bucket):
        return 1
    if hostport(ep) != hostport(storage_ep):
        say(f"WARNING: recordings go to {ep} (bucket '{bucket}'), not the bundled storage at {storage_ep}. "
            f"Expected if that is your own S3; if this install was upgraded from MinIO, see {UPGRADE_DOC}")
    if prepare_sessions(storage_ep, bucket) != 0:
        return 1
    photos = photos_key()
    if photos == 1:
        return 1
    if photos and hostport(ep)[0] != hostport(storage_ep)[0]:
        # Recordings (and so photos) live on an operator's own S3: the key and its scope are theirs.
        if not check_photos_io(ep, photos[0], photos[1], bucket):
            return 1
        photos = None

    bots = bots_account(storage_ep, bucket)
    if bots == 1:
        return 1
    if not (bots or photos):
        return 0
    return grant_and_prove(storage_ep, bucket, bots, photos)


def grant_and_prove(storage_ep: str, bucket: str, bots: "tuple[str, str, str, str] | None",
                    photos: "tuple[str, str] | None") -> int:
    """The bots' and the photos' accounts together: versitygw holds one policy per bucket, so every grant
    on a bucket goes into that bucket's one policy. 0 when each account is limited as required."""
    root_ak, root_sk = os.getenv("MINIO_ACCESS_KEY", ""), os.getenv("MINIO_SECRET_KEY", "")
    rc = s3.client(storage_ep, root_ak, root_sk)
    if not wait_ready(rc, f"storage at {storage_ep}"):
        return 1
    grants: dict[str, list[dict]] = {}
    if photos:
        say(f"people's photos account {accounts.ensure_scoped_account(storage_ep, root_ak, root_sk, *photos)}")
        grants.setdefault(bucket, []).extend(photos_statements(bucket, photos[0]))
    if bots:
        bot_ak, bot_sk, bot_bucket, prefix = bots
        say(f"bucket '{bot_bucket}' {ensure_bucket(rc, bot_bucket)} for bot userdata")
        say(f"scoped userdata account {accounts.ensure_scoped_account(storage_ep, root_ak, root_sk, bot_ak, bot_sk)}")
        grants.setdefault(bot_bucket, []).extend(userdata_policy(bot_bucket, prefix, bot_ak)["Statement"])
    for b, statements in grants.items():
        rc.put_bucket_policy(Bucket=b, Policy=json.dumps(accounts.bucket_policy(statements)))
    sessions_bucket = os.getenv("VEXA_SESSIONS_S3_BUCKET", "").strip() or "vexa-sessions"
    others = [(bot_bucket, prefix)] if bots else []
    if os.getenv("VEXA_SESSIONS_S3_ACCESS_KEY", "").strip():
        others.append((sessions_bucket, ""))
    bad = []
    for _ in range(10):  # the gateway caches IAM for a short while; give a fresh account a moment
        bad = []
        if bots:
            bad += prove_scope(storage_ep, bot_ak, bot_sk, bot_bucket, prefix, rc)
        if photos:
            bad += prove_photos_scope(storage_ep, photos[0], photos[1], bucket, rc, others)
        if not bad:
            break
        time.sleep(2)
    if bad:
        say("STOP: a scoped account is not limited as required: " + "; ".join(bad))
        return 1
    if bots:
        say(f"scoped userdata account read-only on s3://{bot_bucket}/{prefix}/ (list and read allowed; writes, recordings and the rest denied)")
    if photos:
        say(f"people's photos account scoped to s3://{bucket}/{PHOTOS_PREFIX}/ (list, read, write, delete; recordings, the rest of the bucket and other buckets denied)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
