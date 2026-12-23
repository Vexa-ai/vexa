"""Scoped storage accounts: a key pair for each service, reaching only what its bucket policy grants."""
from __future__ import annotations

import hashlib
import os
import urllib.error
import urllib.request
from urllib.parse import quote
from xml.sax.saxutils import escape

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials


# versitygw admin API: PATCH requests on the S3 port, SigV4-signed with the root key, XML bodies.
def admin(endpoint: str, access: str, secret: str, path: str, body: bytes) -> tuple[int, str]:
    url = endpoint.rstrip("/") + path
    req = AWSRequest(method="PATCH", url=url, data=body,
                     headers={"X-Amz-Content-Sha256": hashlib.sha256(body).hexdigest()})
    SigV4Auth(Credentials(access, secret), "s3", os.getenv("STORAGE_REGION", "us-east-1")).add_auth(req)
    r = urllib.request.Request(url, data=body, method="PATCH", headers=dict(req.headers.items()))
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def ensure_scoped_account(endpoint: str, root_ak: str, root_sk: str, ak: str, sk: str) -> str:
    x = lambda v: escape(v)  # noqa: E731
    body = (f"<Account><Access>{x(ak)}</Access><Secret>{x(sk)}</Secret><Role>user</Role>"
            "<UserID>0</UserID><GroupID>0</GroupID><ProjectID>0</ProjectID></Account>").encode()
    status, text = admin(endpoint, root_ak, root_sk, "/create-user", body)
    if status in (200, 201):
        return "created"
    if "exist" not in text.lower():
        raise RuntimeError(f"create-user answered {status}: {text[:300]}")
    body = f"<MutableProps><Secret>{x(sk)}</Secret><Role>user</Role></MutableProps>".encode()
    status, text = admin(endpoint, root_ak, root_sk, f"/update-user?access={quote(ak, safe='')}", body)
    if status not in (200, 201, 204):
        raise RuntimeError(f"update-user answered {status}: {text[:300]}")
    return "updated"


def bucket_policy(statements: list[dict]) -> dict:
    return {"Version": "2012-10-17", "Statement": statements}
