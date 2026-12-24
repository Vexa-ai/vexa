"""People's photos: admin-api's grant reaches only `person-photos/`, proved by trying it."""
from __future__ import annotations

import os
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

from . import endpoint as s3
from .endpoint import code_of, say

#: Where admin-api keeps people's photos (vexa_identity/person/photo/storage.py PREFIX), and all it may do there.
PHOTOS_PREFIX = "person-photos"
PHOTOS_ACTIONS = ("s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject")


def photos_statements(bucket: str, principal: str) -> list[dict]:
    """admin-api's account: list, read, write and delete under ``person-photos/``, and nothing else."""
    return [
        {"Sid": "VexaPhotosList", "Effect": "Allow", "Principal": {"AWS": [principal]},
         "Action": ["s3:ListBucket"], "Resource": [f"arn:aws:s3:::{bucket}"],
         "Condition": {"StringLike": {"s3:prefix": [f"{PHOTOS_PREFIX}/*"]}}},
        {"Sid": "VexaPhotosObjects", "Effect": "Allow", "Principal": {"AWS": [principal]},
         "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
         "Resource": [f"arn:aws:s3:::{bucket}/{PHOTOS_PREFIX}/*"]},
    ]


def prove_photos_scope(endpoint: str, ak: str, sk: str, bucket: str, root, others: "list[tuple[str, str]]") -> list[str]:
    """The photos key: write, read, list and delete (one and many) under person-photos/ allowed. A probe
    under recordings/, one at the bucket's root and one in each of ``others`` (bucket, key prefix):
    read, overwrite and delete denied, and listings of recordings/ and the bucket denied. The foreign
    probes are written and removed by root."""
    c = s3.client(endpoint, ak, sk)
    nonce = uuid4().hex
    own = f"{PHOTOS_PREFIX}/.vexa-storage-init-{nonce}"
    foreign = [(bucket, f"recordings/.vexa-storage-init-{nonce}"), (bucket, f".vexa-storage-init/{nonce}/not-photos")]
    foreign += [(b, f"{p.strip('/') + '/' if p.strip('/') else ''}.vexa-storage-init-{nonce}") for b, p in others]
    for b, k in foreign:
        root.put_object(Bucket=b, Key=k, Body=b"not a photo")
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

    allowed("write a photo", lambda: c.put_object(Bucket=bucket, Key=own, Body=b"photo"))
    allowed("read a photo", lambda: c.get_object(Bucket=bucket, Key=own)["Body"].read())
    allowed("list person-photos/", lambda: c.list_objects_v2(Bucket=bucket, Prefix=f"{PHOTOS_PREFIX}/"))
    allowed("delete a photo", lambda: c.delete_object(Bucket=bucket, Key=own))
    allowed("write a second photo", lambda: c.put_object(Bucket=bucket, Key=own + "-2", Body=b"photo"))

    def delete_many():
        r = c.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": own + "-2"}]})
        if r.get("Errors"):
            raise ClientError({"Error": {"Code": r["Errors"][0].get("Code", "AccessDenied")}}, "DeleteObjects")
    allowed("delete a person's photos in one call", delete_many)
    denied("list recordings/", lambda: c.list_objects_v2(Bucket=bucket, Prefix="recordings/"))
    denied("list the whole bucket", lambda: c.list_objects_v2(Bucket=bucket))
    for b, k in foreign:
        where = f"s3://{b}/{k.rsplit('/', 1)[0] + '/' if '/' in k else ''}"
        denied(f"read in {where}", lambda b=b, k=k: c.get_object(Bucket=b, Key=k)["Body"].read())
        denied(f"overwrite in {where}", lambda b=b, k=k: c.put_object(Bucket=b, Key=k, Body=b"x"))
        denied(f"delete in {where}", lambda b=b, k=k: c.delete_object(Bucket=b, Key=k))
    for b, k in foreign:
        try:
            if root.get_object(Bucket=b, Key=k)["Body"].read() != b"not a photo":
                bad.append(f"s3://{b}/{k} changed during the check")
        except ClientError:
            bad.append(f"s3://{b}/{k} was removed during the check")
    for b, k in foreign + [(bucket, own), (bucket, own + "-2")]:
        try:
            root.delete_object(Bucket=b, Key=k)
        except ClientError:
            pass
    return bad


def check_photos_io(endpoint: str, ak: str, sk: str, bucket: str) -> bool:
    """An operator's own S3: the photos key writes, reads and deletes a probe under person-photos/."""
    key = f"{PHOTOS_PREFIX}/.vexa-storage-init-{uuid4().hex}"
    try:
        c = s3.client(endpoint, ak, sk)
        c.put_object(Bucket=bucket, Key=key, Body=b"photo")
        if c.get_object(Bucket=bucket, Key=key)["Body"].read() != b"photo":
            raise ValueError("probe bytes differ")
        c.delete_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError, ValueError, OSError) as e:
        say(f"STOP: the photos key cannot write, read and delete under s3://{bucket}/{PHOTOS_PREFIX}/ at {endpoint} ({code_of(e)})")
        return False
    say(f"photos key: PUT/GET/DELETE verified under s3://{bucket}/{PHOTOS_PREFIX}/ at {endpoint}")
    return True


def photos_key() -> "tuple[str, str] | None | int":
    """admin-api's photos pair, None when unset, 1 when it is a root pair's (a stop)."""
    ak = os.getenv("VEXA_PHOTOS_S3_ACCESS_KEY", "").strip()
    sk = os.getenv("VEXA_PHOTOS_S3_SECRET_KEY", "").strip()
    if not (ak and sk):
        say("people's photos: no VEXA_PHOTOS_S3_ACCESS_KEY / _SECRET_KEY; admin-api shows initials")
        return None
    root_access = {v for v in (os.getenv("MINIO_ACCESS_KEY", ""), os.getenv("S3_ACCESS_KEY", "")) if v}
    root_secret = {v for v in (os.getenv("MINIO_SECRET_KEY", ""), os.getenv("S3_SECRET_KEY", "")) if v}
    if ak in root_access:
        say("STOP: VEXA_PHOTOS_S3_ACCESS_KEY is a storage root or recordings key. admin-api's photos need their own scoped key pair.")
        return 1
    if sk in root_secret:
        say("STOP: VEXA_PHOTOS_S3_SECRET_KEY is a storage root or recordings secret. admin-api's photos need their own scoped key pair.")
        return 1
    return ak, sk
