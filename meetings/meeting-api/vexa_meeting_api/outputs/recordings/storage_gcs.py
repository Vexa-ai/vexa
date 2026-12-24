"""``Storage`` over a Google Cloud Storage bucket."""
from __future__ import annotations

from typing import BinaryIO

from vexa_meeting_api.outputs.recordings.storage_cloud import CloudStorage


class GCSStorage(CloudStorage):
    """``Storage`` over a Google Cloud Storage bucket, reached with Application Default Credentials:
    the service account the workload runs as, or the key file GOOGLE_APPLICATION_CREDENTIALS names."""

    store = "gcs"

    # An object over 8 MiB goes up in parts of that size, each its own request. The SDK's own default is
    # one request of up to 100 MiB under a 60 s timeout, which a slow uplink never finishes. The retry
    # budget covers several timeouts, so a part that stalled once is sent again.
    PART_BYTES = 8 * 1024 * 1024
    PART_TIMEOUT_S = 120
    UPLOAD_RETRY_S = 4 * PART_TIMEOUT_S

    def __init__(self, *, bucket: str):
        self._name = bucket
        self._bucket = None

    def _b(self):
        if self._bucket is None:
            from google.cloud import storage

            # No project: only creating or listing buckets asks for one.
            self._bucket = storage.Client(project=None).bucket(self._name)
        return self._bucket

    def _not_found(self):
        from google.api_core.exceptions import NotFound

        return NotFound

    async def upload(self, key: str, data: "bytes | BinaryIO", *, content_type: str) -> None:
        def _upload() -> None:
            from google.cloud.storage.retry import DEFAULT_RETRY

            blob = self._b().blob(key, chunk_size=self.PART_BYTES)
            send = blob.upload_from_string if isinstance(data, bytes) else blob.upload_from_file
            send(data, content_type=content_type, timeout=self.PART_TIMEOUT_S,
                 retry=DEFAULT_RETRY.with_timeout(self.UPLOAD_RETRY_S))

        await self._run(_upload)

    async def list_detailed(self, prefix: str) -> list[dict]:
        return await self._run(lambda: self._rows(
            (b.name, b.size, b.updated) for b in self._b().list_blobs(prefix=prefix)
        ))

    async def get(self, key: str) -> bytes:
        return await self._read(key, lambda: self._b().blob(key).download_as_bytes())

    async def get_range(self, key: str, start: int, end: int) -> bytes:
        # Both ends are inclusive, here and in the SDK.
        return await self._read(key, lambda: self._b().blob(key).download_as_bytes(start=start, end=end))

    async def size(self, key: str) -> int:
        def _size() -> int:
            blob = self._b().blob(key)
            blob.reload()  # the metadata, not the body
            return int(blob.size or 0)

        return await self._read(key, _size)

    async def exists(self, key: str) -> bool:
        return await self._run(lambda: self._b().blob(key).exists())

    async def delete(self, key: str) -> None:
        await self._remove(key, lambda: self._b().blob(key).delete())
