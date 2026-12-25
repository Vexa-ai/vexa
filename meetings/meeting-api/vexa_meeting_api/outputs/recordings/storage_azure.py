"""``Storage`` over an Azure Blob container."""
from __future__ import annotations

from typing import BinaryIO, Optional

from vexa_meeting_api.outputs.recordings.storage_cloud import CloudStorage


class AzureBlobStorage(CloudStorage):
    """``Storage`` over an Azure Blob container, reached with a connection string, or with an account
    URL and the workload's own identity (``DefaultAzureCredential``), which needs no stored key."""

    store = "azure"

    def __init__(self, *, container: str, connection_string: Optional[str] = None,
                 account_url: Optional[str] = None):
        if bool(connection_string) == bool(account_url):
            raise ValueError("AzureBlobStorage takes a connection_string or an account_url, one of them")
        self._container = container
        self._connection_string = connection_string
        self._account_url = account_url
        self._client = None

    def _c(self):
        if self._client is None:
            from azure.storage.blob import BlobServiceClient

            if self._connection_string:
                service = BlobServiceClient.from_connection_string(self._connection_string)
            else:
                from azure.identity import DefaultAzureCredential

                service = BlobServiceClient(self._account_url, credential=DefaultAzureCredential())
            self._client = service.get_container_client(self._container)
        return self._client

    def _not_found(self):
        from azure.core.exceptions import ResourceNotFoundError

        return ResourceNotFoundError

    async def upload(self, key: str, data: "bytes | BinaryIO", *, content_type: str) -> None:
        from azure.storage.blob import ContentSettings

        # overwrite: a bot sends a chunk again when it did not see the answer, and Azure refuses an
        # existing name by default.
        await self._run(lambda: self._c().upload_blob(
            name=key, data=data, overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        ))

    async def list_detailed(self, prefix: str) -> list[dict]:
        return await self._run(lambda: self._rows(
            (b.name, b.size, b.last_modified) for b in self._c().list_blobs(name_starts_with=prefix)
        ))

    async def get(self, key: str) -> bytes:
        return await self._read(key, lambda: self._c().download_blob(key).readall())

    async def get_range(self, key: str, start: int, end: int) -> bytes:
        # The port's end is inclusive; the SDK takes an offset and a length.
        return await self._read(
            key, lambda: self._c().download_blob(key, offset=start, length=end - start + 1).readall()
        )

    async def size(self, key: str) -> int:
        return await self._read(
            key, lambda: int(self._c().get_blob_client(key).get_blob_properties().size)
        )

    async def exists(self, key: str) -> bool:
        return await self._run(lambda: self._c().get_blob_client(key).exists())

    async def delete(self, key: str) -> None:
        await self._remove(key, lambda: self._c().delete_blob(key))
