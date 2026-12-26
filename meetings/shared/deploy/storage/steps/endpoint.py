"""Which object store this deployment uses, and how to reach it."""
from __future__ import annotations

import os
import time
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

UPGRADE_DOC = "https://docs.vexa.ai/upgrade-from-minio"


def say(msg: str) -> None:
    print(f"[storage-init] {msg}", flush=True)


def endpoint_meeting_api_uses() -> str:
    explicit = os.getenv("S3_ENDPOINT")
    if explicit:
        return explicit
    ep = os.getenv("MINIO_ENDPOINT", "minio:9000")
    if ep.startswith(("http://", "https://")):
        return ep
    scheme = "https" if os.getenv("MINIO_SECURE", "false").lower() == "true" else "http"
    return f"{scheme}://{ep}"


def hostport(url: str) -> tuple[str, int]:
    u = urlparse(url)
    return (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80)


def client(endpoint: str, access: str, secret: str):
    return boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=access, aws_secret_access_key=secret,
        config=Config(retries={"max_attempts": 2}, connect_timeout=5, read_timeout=30),
    )


def code_of(e: Exception) -> str:
    if isinstance(e, ClientError):
        return e.response.get("Error", {}).get("Code", "") or str(e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
    return type(e).__name__


def wait_ready(c, what: str, seconds: int = 60) -> bool:
    deadline = time.time() + seconds
    while True:
        try:
            c.list_buckets()
            return True
        except (ClientError, BotoCoreError) as e:
            if time.time() > deadline:
                say(f"{what} did not answer within {seconds}s ({code_of(e)})")
                return False
            time.sleep(2)
