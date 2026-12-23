"""The recordings bucket exists, and a real write, read and delete against it succeeds."""
from __future__ import annotations

from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

from . import endpoint as s3
from .endpoint import UPGRADE_DOC, code_of, say


def ensure_bucket(c, bucket: str) -> str:
    try:
        c.head_bucket(Bucket=bucket)
        return "present"
    except ClientError as e:
        if code_of(e) not in ("404", "NoSuchBucket", "NotFound"):
            raise
    try:
        c.create_bucket(Bucket=bucket)
        return "created"
    except ClientError as e:
        if code_of(e) in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            return "present"
        raise


def check_readiness(endpoint: str, access: str, secret: str, bucket: str) -> bool:
    """Prove bucket access and object I/O without touching any recording keys."""
    step = "connect"
    c = None
    key = f".vexa-storage-init/{uuid4().hex}"
    payload = b"vexa storage readiness"
    probe_written = False
    try:
        c = s3.client(endpoint, access, secret)
        step = "HEAD bucket"
        try:
            c.head_bucket(Bucket=bucket)
        except ClientError as e:
            if code_of(e) not in ("404", "NoSuchBucket", "NotFound"):
                raise
            step = "CREATE bucket"
            try:
                c.create_bucket(Bucket=bucket)
            except ClientError as e:
                if code_of(e) != "BucketAlreadyOwnedByYou":
                    raise
        step = "PUT probe"
        c.put_object(Bucket=bucket, Key=key, Body=payload)
        probe_written = True
        step = "GET probe"
        body = c.get_object(Bucket=bucket, Key=key)["Body"]
        try:
            actual = body.read()
        finally:
            body.close()
        step = "compare bytes"
        if actual != payload:
            raise ValueError("probe bytes differ")
        step = "DELETE probe"
        c.delete_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError, ValueError, OSError) as e:
        cleanup = ""
        if probe_written and step != "DELETE probe":
            try:
                c.delete_object(Bucket=bucket, Key=key)
            except (BotoCoreError, ClientError, OSError) as cleanup_error:
                cleanup = f"; DELETE probe cleanup also failed ({code_of(cleanup_error)})"
        say(f"STOP: endpoint {endpoint}, bucket '{bucket}', step {step} failed ({code_of(e)}){cleanup}. "
            f"For installs upgraded from MinIO, see {UPGRADE_DOC}")
        return False
    say(f"Ready: endpoint {endpoint}, bucket '{bucket}'; PUT/GET bytes verified and probe deleted.")
    return True
