"""``Storage`` over an S3 or MinIO bucket (boto3)."""
from __future__ import annotations

import asyncio
from typing import BinaryIO, Optional


class S3Storage:
    """One bucket. boto3 is synchronous, so every call runs on a worker thread and the event
    loop keeps serving. The client is made on first use."""

    store = "s3"

    def __init__(self, *, bucket: str, endpoint_url: Optional[str] = None,
                 access_key: Optional[str] = None, secret_key: Optional[str] = None):
        self._bucket = bucket
        self._endpoint = endpoint_url
        self._access_key = access_key
        self._secret_key = secret_key
        self._client = None

    def _c(self):
        if self._client is None:
            import boto3

            self._client = boto3.client(
                "s3", endpoint_url=self._endpoint,
                aws_access_key_id=self._access_key, aws_secret_access_key=self._secret_key,
            )
        return self._client

    async def _run(self, fn, *args, **kwargs):
        """Run one blocking boto3 call on a worker thread."""
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def upload(self, key: str, data: "bytes | BinaryIO", *, content_type: str) -> None:
        await self._run(self._c().put_object, Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    async def list(self, prefix: str) -> list[str]:
        """Every key under the prefix, sorted. S3 answers 1000 keys a page; a recording has
        more chunks than that."""
        return [o["key"] for o in await self.list_detailed(prefix)]

    async def get(self, key: str) -> bytes:
        obj = await self._run(self._c().get_object, Bucket=self._bucket, Key=key)
        return await self._run(obj["Body"].read)

    async def size(self, key: str) -> int:
        head = await self._run(self._c().head_object, Bucket=self._bucket, Key=key)
        return int(head["ContentLength"])

    #: Bytes per read from an open S3 body. One piece is what a streamed media read holds in memory
    #: at a time; 256 KiB keeps the thread hops per 33 MB master near 130.
    STREAM_PIECE_BYTES = 256 * 1024

    async def open_range(self, key: str, start: int, end: int):
        # The GET is made here (a missing key raises before the caller starts a response); the
        # body is then read one piece per thread hop as the iterator is consumed, and closed when
        # the iterator finishes or is closed early (a client that stops listening).
        resp = await self._run(
            self._c().get_object, Bucket=self._bucket, Key=key, Range=f"bytes={start}-{end}"
        )
        body = resp["Body"]
        piece_bytes = self.STREAM_PIECE_BYTES

        async def pieces():
            try:
                while True:
                    piece = await self._run(body.read, piece_bytes)
                    if not piece:
                        return
                    yield piece
            finally:
                body.close()

        return pieces()

    async def exists(self, key: str) -> bool:
        """False only when the store says the object is not there; any other refusal raises
        ``StorageUnavailable``, since a store fault read as "absent" would rebuild a master or answer 404
        for a file that exists."""
        from botocore.exceptions import ClientError

        from vexa_meeting_api.outputs.recordings.errors import StorageUnavailable

        try:
            await self._run(self._c().head_object, Bucket=self._bucket, Key=key)
            return True
        except ClientError as e:
            error = e.response.get("Error") or {}
            status = (e.response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
            if error.get("Code") in ("404", "NoSuchKey", "NotFound") or status == 404:
                return False
            raise StorageUnavailable(f"the object store did not answer: {error.get('Code') or status}") from e

    async def list_detailed(self, prefix: str) -> list[dict]:
        """Key, size and modification time (epoch seconds) of every object under the prefix, read
        page by page to the end. Raises ``RuntimeError`` when the backend reports more pages and
        gives no token for the next one: a partial listing would assemble a partial master."""
        out: list[dict] = []
        token: Optional[str] = None
        while True:
            kw = {"Bucket": self._bucket, "Prefix": prefix}
            if token is not None:
                kw["ContinuationToken"] = token
            resp = await self._run(self._c().list_objects_v2, **kw)
            for o in resp.get("Contents", []):
                lm = o.get("LastModified")
                out.append({
                    "key": o["Key"],
                    "size": int(o.get("Size") or 0),
                    "last_modified": lm.timestamp() if lm is not None else 0.0,
                })
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                raise RuntimeError(
                    f"list_objects_v2 reported IsTruncated with no NextContinuationToken "
                    f"(prefix={prefix!r}); object listing may be incomplete"
                )
        return sorted(out, key=lambda o: o["key"])

    async def delete(self, key: str) -> None:
        await self._run(self._c().delete_object, Bucket=self._bucket, Key=key)
