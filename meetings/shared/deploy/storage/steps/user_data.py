"""The bots' grant: read-only on one prefix, proved by trying what must work and what must be refused."""
from __future__ import annotations

import os
from uuid import uuid4

from botocore.exceptions import ClientError

from . import endpoint as s3
from .endpoint import code_of, hostport, say
from .photos import PHOTOS_PREFIX

#: What the bots' account may do, and nothing more: list and read its own prefix.
BOT_USERDATA_ACTIONS = ("s3:ListBucket", "s3:GetObject")


def bots_account(storage_ep: str, recordings: str) -> "tuple[str, str, str, str] | None | int":
    """The bots' pair, bucket and prefix; None when bots have no pair on this storage, 1 on a stop."""
    ep = os.getenv("BOT_S3_ENDPOINT", "").strip()
    ak, sk = os.getenv("BOT_S3_ACCESS_KEY", "").strip(), os.getenv("BOT_S3_SECRET_KEY", "").strip()
    if not (ep and ak and sk) or hostport(ep)[0] != hostport(storage_ep)[0]:
        return None
    prefix = os.getenv("BOT_USERDATA_S3_PATH", "").strip().strip("/")
    if not prefix:
        say("STOP: BOT_S3_* point at this storage but BOT_USERDATA_S3_PATH is empty; the scoped account needs its own prefix.")
        return 1
    if prefix == PHOTOS_PREFIX or prefix.startswith(PHOTOS_PREFIX + "/"):
        say(f"STOP: BOT_USERDATA_S3_PATH is under {PHOTOS_PREFIX}/, admin-api's photos prefix. Bot userdata needs its own prefix.")
        return 1
    # Neither half of the bots' pair may be a root pair's (this storage's or an operator S3's):
    # meeting-api refuses such a spawn too. Names only — never a value.
    root_access = {v for v in (os.getenv("MINIO_ACCESS_KEY", ""), os.getenv("S3_ACCESS_KEY", "")) if v}
    root_secret = {v for v in (os.getenv("MINIO_SECRET_KEY", ""), os.getenv("S3_SECRET_KEY", "")) if v}
    if ak in root_access:
        say("STOP: BOT_S3_ACCESS_KEY is the storage root key. Authenticated bots need their own scoped key pair.")
        return 1
    if sk in root_secret:
        say("STOP: BOT_S3_SECRET_KEY is a storage root secret. Authenticated bots need their own scoped key pair.")
        return 1
    return ak, sk, os.getenv("BOT_S3_BUCKET", "").strip() or recordings, prefix


def userdata_policy(bucket: str, prefix: str, principal: str) -> dict:
    """The bots' account: READ-ONLY on ``<prefix>/``. No PutObject, no DeleteObject — a bot restores
    the stored session and never writes it (meeting-api does, with this storage's own pair)."""
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Sid": "VexaBotUserdataList", "Effect": "Allow", "Principal": {"AWS": [principal]},
             "Action": ["s3:ListBucket"], "Resource": [f"arn:aws:s3:::{bucket}"],
             "Condition": {"StringLike": {"s3:prefix": [f"{prefix}/*"]}}},
            {"Sid": "VexaBotUserdataRead", "Effect": "Allow", "Principal": {"AWS": [principal]},
             "Action": ["s3:GetObject"],
             "Resource": [f"arn:aws:s3:::{bucket}/{prefix}/*"]},
        ],
    }


def prove_scope(endpoint: str, ak: str, sk: str, bucket: str, prefix: str, root) -> list[str]:
    """Own prefix: list and read allowed, write and delete denied. A probe outside it and listings of
    recordings/ and the bucket: denied. The probes are written by root and removed by root."""
    c = s3.client(endpoint, ak, sk)
    nonce = uuid4().hex
    other = f".vexa-storage-init/{nonce}/scope"
    root.put_object(Bucket=bucket, Key=other, Body=b"not yours")
    probe = f"{prefix}/.vexa-scope-check-{nonce}"
    root.put_object(Bucket=bucket, Key=probe, Body=b"stored session")
    new_key = f"{prefix}/.vexa-scope-check-{nonce}-new"
    bad: list[str] = []

    def allowed(label, fn):
        try:
            fn()
        except ClientError as e:
            bad.append(f"{label} was denied ({code_of(e)}) but must be allowed")

    def denied(label, fn):
        try:
            fn()
            bad.append(f"{label} was allowed but must be denied")
        except ClientError:
            pass

    allowed("get own prefix", lambda: c.get_object(Bucket=bucket, Key=probe)["Body"].read())
    allowed("list own prefix", lambda: c.list_objects_v2(Bucket=bucket, Prefix=f"{prefix}/"))
    denied("overwrite an object in own prefix", lambda: c.put_object(Bucket=bucket, Key=probe, Body=b"x"))
    denied("create an object in own prefix", lambda: c.put_object(Bucket=bucket, Key=new_key, Body=b"x"))
    denied("delete an object in own prefix", lambda: c.delete_object(Bucket=bucket, Key=probe))
    denied("list recordings/", lambda: c.list_objects_v2(Bucket=bucket, Prefix="recordings/"))
    denied("list the whole bucket", lambda: c.list_objects_v2(Bucket=bucket))
    denied("get an object outside own prefix", lambda: c.get_object(Bucket=bucket, Key=other)["Body"].read())
    denied("overwrite an object outside own prefix", lambda: c.put_object(Bucket=bucket, Key=other, Body=b"x"))
    denied("delete an object outside own prefix", lambda: c.delete_object(Bucket=bucket, Key=other))
    for key, body, where in ((other, b"not yours", "outside"), (probe, b"stored session", "in")):
        try:
            if root.get_object(Bucket=bucket, Key=key)["Body"].read() != body:
                bad.append(f"an object {where} own prefix changed during the check")
        except ClientError:
            bad.append(f"an object {where} own prefix was removed during the check")
    for key in (other, probe, new_key):
        try:
            root.delete_object(Bucket=bucket, Key=key)
        except ClientError:
            pass
    return bad
