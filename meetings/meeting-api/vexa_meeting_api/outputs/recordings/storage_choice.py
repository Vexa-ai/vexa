"""The one place that picks the recordings store, from ``STORAGE_BACKEND``."""
from __future__ import annotations

import logging
import os

from vexa_meeting_api.outputs.recordings.storage_azure import AzureBlobStorage
from vexa_meeting_api.outputs.recordings.storage_gcs import GCSStorage
from vexa_meeting_api.outputs.recordings.storage_s3 import S3Storage

log = logging.getLogger("meeting_api.recordings")


def build_storage_from_env():
    """The recordings store ``STORAGE_BACKEND`` names: ``azure`` is Azure Blob, ``gcs`` is
    Google Cloud Storage, anything else is the S3-compatible store. The same value is stamped on each
    recording, so the label says where its bytes are. A chosen store without its settings stops the
    boot, naming them; found later, it would lose every recording uploaded until then."""
    backend = _env("STORAGE_BACKEND").lower()
    if backend == "azure":
        connection_string = _env("AZURE_STORAGE_CONNECTION_STRING")
        account_url = _env("AZURE_STORAGE_ACCOUNT_URL")
        if not (connection_string or account_url):
            raise RuntimeError("STORAGE_BACKEND=azure needs AZURE_STORAGE_CONNECTION_STRING or "
                               "AZURE_STORAGE_ACCOUNT_URL")
        return AzureBlobStorage(
            container=_env("AZURE_STORAGE_CONTAINER") or "vexa",
            connection_string=connection_string or None,
            account_url=None if connection_string else account_url,
        )
    if backend == "gcs":
        bucket = _env("GCS_BUCKET")
        if not bucket:
            raise RuntimeError("STORAGE_BACKEND=gcs needs GCS_BUCKET")
        return GCSStorage(bucket=bucket)
    if backend not in ("", "minio", "s3"):
        log.warning("STORAGE_BACKEND=%s names no store of its own; recordings go to the "
                    "S3-compatible store", backend)
    return S3Storage(
        bucket=os.getenv("MINIO_BUCKET", os.getenv("RECORDING_BUCKET", "vexa")),
        endpoint_url=os.getenv("S3_ENDPOINT") or _minio_endpoint_url(),
        access_key=os.getenv("S3_ACCESS_KEY") or os.getenv("MINIO_ACCESS_KEY"),
        secret_key=os.getenv("S3_SECRET_KEY") or os.getenv("MINIO_SECRET_KEY"),
    )


def _minio_endpoint_url() -> str:
    """An http(s) URL from MINIO_ENDPOINT (host:port) + MINIO_SECURE."""
    endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000")
    if endpoint.startswith("http://") or endpoint.startswith("https://"):
        return endpoint
    scheme = "https" if os.getenv("MINIO_SECURE", "false").lower() == "true" else "http"
    return f"{scheme}://{endpoint}"


def _env(name: str) -> str:
    """A setting with blank read as unset: compose passes an unset ``${VAR:-}`` as an empty string."""
    return (os.getenv(name) or "").strip()
