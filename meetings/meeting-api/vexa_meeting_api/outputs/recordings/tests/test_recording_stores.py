"""The recordings store the operator chooses with STORAGE_BACKEND.

Each cloud adapter runs over a stand-in for its SDK that keeps the SDK's own habits (Azure refuses an
existing name unless told to overwrite, Google's range end is inclusive, listings are fetched while iterated, a missing object is the
SDK's own exception). The last tests run the same checks through the real SDKs against an account or an
emulator, when one is given (STORAGE_EMULATOR_HOST is the Google SDK's own setting for an emulator):

    MEETING_API_TEST_AZURE_CONNECTION_STRING=… MEETING_API_TEST_GCS_PROJECT=… \\
      uv run --group production pytest tests/test_recording_stores.py
"""
from __future__ import annotations

import os
import sys
import threading
import types
import uuid
from datetime import datetime, timezone
from io import BytesIO

import pytest

from vexa_meeting_api.outputs.recordings.storage_azure import AzureBlobStorage
from vexa_meeting_api.outputs.recordings.storage_choice import build_storage_from_env
from vexa_meeting_api.outputs.recordings.storage_gcs import GCSStorage
from vexa_meeting_api.outputs.recordings.storage_s3 import S3Storage

SETTINGS = (
    "STORAGE_BACKEND", "AZURE_STORAGE_CONNECTION_STRING", "AZURE_STORAGE_ACCOUNT_URL",
    "AZURE_STORAGE_CONTAINER", "GCS_BUCKET", "MINIO_BUCKET", "MINIO_ENDPOINT", "MINIO_SECURE", "MINIO_ACCESS_KEY",
    "MINIO_SECRET_KEY", "S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", "RECORDING_BUCKET",
)
WRITTEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_storage_settings(monkeypatch):
    for key in SETTINGS:
        monkeypatch.delenv(key, raising=False)


async def check_store(store, prefix: str) -> None:
    """What the recordings code relies on, for any store."""
    a, b, other = f"{prefix}/a/000000.wav", f"{prefix}/a/000001.wav", f"{prefix}/b/000000.wav"
    for key, body in ((b, b"second"), (other, b"other"), (a, b"first"), (a, BytesIO(b"0123456789"))):
        await store.upload(key, body, content_type="audio/wav")  # the last one replaces the first
    assert await store.get(a) == b"0123456789"
    assert await store.size(a) == 10
    assert await store.get_range(a, 0, 0) == b"0"
    assert await store.get_range(a, 2, 4) == b"234"
    assert await store.get_range(a, 7, 9) == b"789"
    store.STREAM_PIECE_BYTES = 4
    assert [p async for p in await store.open_range(a, 0, 9)] == [b"0123", b"4567", b"89"]
    assert [p async for p in await store.open_range(a, 2, 5)] == [b"2345"]
    assert await store.list(f"{prefix}/a/") == [a, b]
    rows = await store.list_detailed(f"{prefix}/a/")
    assert [(r["key"], r["size"]) for r in rows] == [(a, 10), (b, 6)]
    assert all(isinstance(r["last_modified"], float) and r["last_modified"] > 0 for r in rows)
    assert await store.exists(a) is True

    missing = f"{prefix}/missing.wav"
    assert await store.exists(missing) is False
    for read in (store.get(missing), store.size(missing), store.get_range(missing, 0, 1),
                 store.open_range(missing, 0, 1)):
        with pytest.raises(KeyError):
            await read
    for key in (a, b, other):
        await store.delete(key)
    await store.delete(a)  # already gone
    assert await store.list(f"{prefix}/") == []


# ── Azure Blob ───────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def azure(monkeypatch):
    """A stand-in Azure SDK; returns what the adapter did with it."""
    seen = types.SimpleNamespace(blobs={}, types={}, opened=[], threads=set(), refuse=None)

    class ResourceNotFoundError(Exception):
        pass

    def blob_at(key):
        if seen.refuse:
            raise seen.refuse
        seen.threads.add(threading.get_ident())
        if key not in seen.blobs:
            raise ResourceNotFoundError(key)
        return types.SimpleNamespace(name=key, size=len(seen.blobs[key]), last_modified=WRITTEN)

    class Blob:
        def __init__(self, key):
            self.key = key

        def get_blob_properties(self):
            return blob_at(self.key)

        def exists(self):
            try:
                return bool(blob_at(self.key))
            except ResourceNotFoundError:
                return False

    class Container:
        def upload_blob(self, name, data, overwrite=False, content_settings=None):
            data = data if isinstance(data, bytes) else data.read()
            seen.threads.add(threading.get_ident())
            if name in seen.blobs and not overwrite:
                raise RuntimeError("BlobAlreadyExists")
            seen.blobs[name], seen.types[name] = bytes(data), content_settings.content_type

        def download_blob(self, key, offset=0, length=None):
            blob_at(key)
            body = seen.blobs[key][offset:None if length is None else offset + length]
            return types.SimpleNamespace(readall=lambda: body)

        def list_blobs(self, name_starts_with=""):
            for key in list(seen.blobs):  # insertion order: the adapter does the sorting
                if key.startswith(name_starts_with):
                    yield blob_at(key)

        def get_blob_client(self, key):
            return Blob(key)

        def delete_blob(self, key):
            blob_at(key)
            del seen.blobs[key]

    class BlobServiceClient:
        def __init__(self, account_url, credential=None):
            seen.opened.append((account_url, credential))

        @classmethod
        def from_connection_string(cls, value):
            return cls(value)

        def get_container_client(self, name):
            seen.opened.append(name)
            return Container()

    def module(name, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)

    for package in ("azure", "azure.core", "azure.storage"):
        module(package, __path__=[])
    module("azure.core.exceptions", ResourceNotFoundError=ResourceNotFoundError)
    module("azure.storage.blob", BlobServiceClient=BlobServiceClient,
           ContentSettings=lambda content_type: types.SimpleNamespace(content_type=content_type))
    module("azure.identity", DefaultAzureCredential=lambda: "workload-identity")
    return seen


async def test_azure_store_keeps_the_recordings_contract(azure):
    await check_store(AzureBlobStorage(container="tapes", connection_string="cs"), "recordings/7")
    assert azure.opened == [("cs", None), "tapes"]
    assert set(azure.types.values()) == {"audio/wav"}
    assert threading.get_ident() not in azure.threads, "a blocking SDK call ran on the event loop"


async def test_azure_store_reaches_an_account_with_the_workload_identity(azure):
    url = "https://acct.blob.core.windows.net"
    await AzureBlobStorage(container="tapes", account_url=url).exists("k")
    assert azure.opened == [(url, "workload-identity"), "tapes"]


async def test_a_refused_question_is_not_answered_as_absent(azure):
    azure.refuse = PermissionError("AuthorizationFailure")
    with pytest.raises(PermissionError):
        await AzureBlobStorage(container="tapes", connection_string="cs").exists("k")


# ── Google Cloud Storage ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def gcs(monkeypatch):
    """A stand-in Google SDK; returns what the adapter did with it."""
    seen = types.SimpleNamespace(objects={}, uploads=[], opened=[], threads=set(), refuse=None)

    class NotFound(Exception):
        pass

    class Blob:
        def __init__(self, name, chunk_size=None):
            self.name, self.chunk_size, self.size, self.updated = name, chunk_size, None, None

        def _body(self):
            if seen.refuse:
                raise seen.refuse
            seen.threads.add(threading.get_ident())
            if self.name not in seen.objects:
                raise NotFound(self.name)
            return seen.objects[self.name]

        def reload(self):
            self.size, self.updated = len(self._body()), WRITTEN

        def upload_from_string(self, data, content_type=None, timeout=60, retry=None):
            seen.threads.add(threading.get_ident())
            seen.uploads.append((content_type, self.chunk_size, timeout, retry))
            seen.objects[self.name] = bytes(data)

        def upload_from_file(self, file, content_type=None, timeout=60, retry=None):
            self.upload_from_string(file.read(), content_type, timeout, retry)

        def download_as_bytes(self, start=None, end=None):
            return self._body()[start:None if end is None else end + 1]

        def exists(self):
            try:
                self._body()
                return True
            except NotFound:
                return False

        def delete(self):
            self._body()
            del seen.objects[self.name]

    class Bucket:
        def blob(self, name, chunk_size=None):
            return Blob(name, chunk_size)

        def list_blobs(self, prefix=""):
            for name in list(seen.objects):
                if name.startswith(prefix):
                    blob = Blob(name)
                    blob.reload()
                    yield blob

    class Client:
        def __init__(self, project="from the environment"):
            seen.opened.append(project)

        def bucket(self, name):
            seen.opened.append(name)
            return Bucket()

    def module(name, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    for package in ("google", "google.api_core"):
        module(package, __path__=[])
    module("google.api_core.exceptions", NotFound=NotFound)
    storage = module("google.cloud.storage", __path__=[], Client=Client)
    module("google.cloud", __path__=[], storage=storage)
    module("google.cloud.storage.retry",
           DEFAULT_RETRY=types.SimpleNamespace(with_timeout=lambda seconds: ("retry for", seconds)))
    return seen


async def test_gcs_store_keeps_the_recordings_contract(gcs):
    await check_store(GCSStorage(bucket="tapes"), "recordings/7")
    assert gcs.opened == [None, "tapes"]
    assert threading.get_ident() not in gcs.threads, "a blocking SDK call ran on the event loop"


async def test_gcs_uploads_in_parts_a_slow_uplink_can_finish(gcs):
    await GCSStorage(bucket="tapes").upload("k", b"x", content_type="audio/webm")
    [(content_type, part, timeout, (_, budget))] = gcs.uploads
    assert content_type == "audio/webm"
    assert part == 8 * 1024 * 1024
    assert budget >= 2 * timeout, "a part that timed out once must have time to be sent again"


async def test_gcs_does_not_answer_a_refused_question_as_absent(gcs):
    gcs.refuse = PermissionError("403")
    with pytest.raises(PermissionError):
        await GCSStorage(bucket="tapes").exists("k")


# ── the choice ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("label", [None, "", "minio", "s3"])
def test_the_s3_store_is_the_default(monkeypatch, label):
    if label is not None:
        monkeypatch.setenv("STORAGE_BACKEND", label)
    monkeypatch.setenv("MINIO_ENDPOINT", "storage:9000")
    monkeypatch.setenv("MINIO_ACCESS_KEY", "ak")
    monkeypatch.setenv("MINIO_SECRET_KEY", "sk")
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", "cs")  # settings alone choose nothing
    store = build_storage_from_env()
    assert isinstance(store, S3Storage)
    assert (store._bucket, store._endpoint, store._access_key, store._secret_key) == (
        "vexa", "http://storage:9000", "ak", "sk")


def test_azure_is_chosen_by_name(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "Azure")
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT_URL", "https://acct.blob.core.windows.net")
    store = build_storage_from_env()
    assert isinstance(store, AzureBlobStorage)
    assert (store._container, store._account_url) == ("vexa", "https://acct.blob.core.windows.net")

    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", "cs")
    monkeypatch.setenv("AZURE_STORAGE_CONTAINER", "tapes")
    store = build_storage_from_env()
    assert (store._container, store._connection_string, store._account_url) == ("tapes", "cs", None)


def test_azure_without_a_way_in_stops_the_boot(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "azure")
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", " ")
    with pytest.raises(RuntimeError, match="AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL"):
        build_storage_from_env()


def test_gcs_is_chosen_by_name_and_needs_its_bucket(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "gcs")
    with pytest.raises(RuntimeError, match="GCS_BUCKET"):
        build_storage_from_env()
    monkeypatch.setenv("GCS_BUCKET", "tapes")
    store = build_storage_from_env()
    assert isinstance(store, GCSStorage)
    assert store._name == "tapes"


# ── the real SDKs, against an account or an emulator ──────────────────────────────────────────────

AZURE = os.environ.get("MEETING_API_TEST_AZURE_CONNECTION_STRING")


@pytest.mark.skipif(not AZURE, reason="MEETING_API_TEST_AZURE_CONNECTION_STRING is unset")
async def test_azure_store_through_the_real_sdk():
    from azure.storage.blob import BlobServiceClient

    container = f"vexa-test-{uuid.uuid4().hex[:12]}"
    service = BlobServiceClient.from_connection_string(AZURE)
    service.create_container(container)
    try:
        await check_store(AzureBlobStorage(container=container, connection_string=AZURE), "recordings/7")
    finally:
        service.delete_container(container)


GCS_PROJECT = os.environ.get("MEETING_API_TEST_GCS_PROJECT")


@pytest.mark.skipif(not GCS_PROJECT, reason="MEETING_API_TEST_GCS_PROJECT is unset")
async def test_gcs_store_through_the_real_sdk():
    from google.cloud import storage

    client = storage.Client(project=GCS_PROJECT)
    bucket = client.create_bucket(f"vexa-test-{uuid.uuid4().hex[:12]}")
    try:
        store = GCSStorage(bucket=bucket.name)
        await check_store(store, "recordings/7")
        master = os.urandom(GCSStorage.PART_BYTES * 2 + 17)  # three parts
        await store.upload("recordings/7/master.webm", master, content_type="audio/webm")
        assert await store.get("recordings/7/master.webm") == master
        await store.delete("recordings/7/master.webm")
    finally:
        bucket.delete()
