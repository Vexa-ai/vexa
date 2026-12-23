"""SessionWriter over S3: meeting-api's own write credentials, the bucket the bots restore from.

The bots' own key pair is read-only, so this writer uses the pair meeting-api holds for recordings. An
operator whose bots restore from another S3 gives meeting-api credentials that can write there."""
from __future__ import annotations

import asyncio
import os
from typing import Optional


class S3SessionWriter:
    # boto3 is imported on first use, and every call runs off the event loop.

    def __init__(self, *, endpoint_url: str, bucket: str,
                 access_key: Optional[str], secret_key: Optional[str]):
        self._endpoint = endpoint_url
        self._bucket = bucket
        self._access_key = access_key
        self._secret_key = secret_key
        self._client = None

    @classmethod
    def from_env(cls, *, endpoint_url: str, bucket: str) -> "S3SessionWriter":
        """Credentials from ``S3_ACCESS_KEY`` / ``S3_SECRET_KEY``, else ``MINIO_ACCESS_KEY`` /
        ``MINIO_SECRET_KEY``."""
        return cls(
            endpoint_url=endpoint_url,
            bucket=bucket,
            access_key=os.getenv("S3_ACCESS_KEY") or os.getenv("MINIO_ACCESS_KEY"),
            secret_key=os.getenv("S3_SECRET_KEY") or os.getenv("MINIO_SECRET_KEY"),
        )

    def _c(self):
        if self._client is None:
            import boto3

            self._client = boto3.client(
                "s3", endpoint_url=self._endpoint,
                aws_access_key_id=self._access_key, aws_secret_access_key=self._secret_key,
            )
        return self._client

    async def put(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._c().put_object, Bucket=self._bucket, Key=key, Body=data,
                                ContentType="application/octet-stream")
