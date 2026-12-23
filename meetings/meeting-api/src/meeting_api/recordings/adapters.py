"""Production adapters — the real ``Storage`` (S3-compatible, Azure Blob or Google Cloud Storage) + ``RecordingRepo`` (SQLAlchemy).

Thin translations of the ports to the concrete clients, as the parent's
``recordings.internal_upload_recording`` (storage upload + the ``SELECT ... FOR UPDATE`` row lock on
``meeting.data``) and ``recording_finalizer`` (master build + upload) do. They carry NO test logic.

``build_storage_from_env`` is the one place that picks the store, from ``STORAGE_BACKEND``.

Heavy imports (boto3, the Azure and Google SDKs, SQLAlchemy) are LAZY (inside the methods / the builders)
so the package imports + unit-tests with the in-memory fakes without those runtime deps in the gate
venv — which is why ``pyproject.toml`` needs no extra pins.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

log = logging.getLogger("meeting_api.recordings")


class S3Storage:
    """``Storage`` over an S3/MinIO bucket (boto3). Lazy client so the package imports without boto3."""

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
        """Run a BLOCKING boto3 call off the event loop (G4). boto3 is synchronous; calling it directly
        inside an async method stalls the whole control plane (a multi-MB master finalize fetches many
        objects). ``asyncio.to_thread`` offloads it to the default thread pool so the loop keeps serving
        lifecycle/webhook/ws traffic. Overridable in tests."""
        import asyncio

        return await asyncio.to_thread(fn, *args, **kwargs)

    async def upload(self, key: str, data: bytes, *, content_type: str) -> None:
        await self._run(self._c().put_object, Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    async def list(self, prefix: str) -> list[str]:
        # S3 (and every S3-compatible backend) caps a single list_objects_v2 response at 1000 keys and
        # signals more via IsTruncated + NextContinuationToken (#769). Loop to exhaustion — a single
        # unpaginated call silently drops every chunk past the first page, so a >1000-chunk recording
        # would assemble a master from only its first 1000 objects.
        keys: list[str] = []
        token: Optional[str] = None
        while True:
            kw = {"Bucket": self._bucket, "Prefix": prefix}
            if token is not None:
                kw["ContinuationToken"] = token
            resp = await self._run(self._c().list_objects_v2, **kw)
            keys.extend(o["Key"] for o in resp.get("Contents", []))
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                # Truncated but no continuation token — the backend contract is broken; stop rather
                # than loop forever, but do NOT swallow it silently.
                raise RuntimeError(
                    f"list_objects_v2 reported IsTruncated with no NextContinuationToken "
                    f"(prefix={prefix!r}); chunk listing may be incomplete"
                )
        return sorted(keys)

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
        # The GET is issued HERE (a missing key raises before the caller starts a response); the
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
        from botocore.exceptions import ClientError

        try:
            await self._run(self._c().head_object, Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False

    async def list_detailed(self, prefix: str) -> list[dict]:
        """Key + Size + LastModified per object, paginated to exhaustion like ``list``.

        Size and LastModified ride the SAME response as the keys, so the janitor's whole sweep costs
        one paginated listing instead of a head_object per tape.
        """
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
                    # boto3 hands back a tz-aware datetime; normalize to epoch seconds here so the
                    # janitor's ordering never depends on a backend's datetime flavour.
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


class _CloudStorage:
    """What the Azure and Google stores share: every call runs the synchronous SDK in a worker thread,
    listings included (their pages are fetched while they are iterated). A missing object is
    ``KeyError(key)``; any other failure is raised, so ``exists`` never answers "absent" for a store
    that refused the question."""

    def _not_found(self) -> type[Exception]:
        raise NotImplementedError

    async def _run(self, fn):
        import asyncio

        return await asyncio.to_thread(fn)

    async def _read(self, key: str, fn):
        try:
            return await self._run(fn)
        except self._not_found() as exc:
            raise KeyError(key) from exc

    async def _remove(self, key: str, fn) -> None:
        try:
            await self._read(key, fn)
        except KeyError:
            # Another replica's sweep, or an earlier try of this deletion, removed it first. That the
            # object was in this store at all is ``deletion.refuse_other_store``'s to say.
            pass

    #: Bytes per piece of ``open_range``. Each piece is a request of its own, so it is larger than the
    #: S3 store's, which reads one open body.
    STREAM_PIECE_BYTES = 4 * 1024 * 1024

    async def open_range(self, key: str, start: int, end: int):
        # The first piece is read HERE: a missing object or a refusal raises before a response starts.
        def upto(at: int) -> int:
            return min(at + self.STREAM_PIECE_BYTES - 1, end)

        first = await self.get_range(key, start, upto(start))

        async def pieces():
            yield first
            at = upto(start) + 1
            while at <= end:
                yield await self.get_range(key, at, upto(at))
                at = upto(at) + 1

        return pieces()

    async def list(self, prefix: str) -> list[str]:
        return [o["key"] for o in await self.list_detailed(prefix)]

    @staticmethod
    def _rows(objects) -> list[dict]:
        """``list_detailed`` rows from ``(name, size, modified datetime)`` triples."""
        return sorted(
            ({"key": name, "size": int(size or 0), "last_modified": when.timestamp() if when else 0.0}
             for name, size, when in objects),
            key=lambda o: o["key"],
        )


class AzureBlobStorage(_CloudStorage):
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

    async def upload(self, key: str, data: bytes, *, content_type: str) -> None:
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


class GCSStorage(_CloudStorage):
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

    async def upload(self, key: str, data: bytes, *, content_type: str) -> None:
        def _upload() -> None:
            from google.cloud.storage.retry import DEFAULT_RETRY

            blob = self._b().blob(key, chunk_size=self.PART_BYTES)
            blob.upload_from_string(
                data, content_type=content_type, timeout=self.PART_TIMEOUT_S,
                retry=DEFAULT_RETRY.with_timeout(self.UPLOAD_RETRY_S),
            )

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


def build_storage_from_env():
    """The recordings store ``STORAGE_BACKEND`` names: ``azure`` is Azure Blob, ``gcs`` is
    Google Cloud Storage, anything else is the S3-compatible store. The same value is stamped on each recording, so the label says where its bytes
    are. A chosen store without its settings stops the boot, naming them; found later, it would lose
    every recording uploaded until then."""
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


def upload_session(session_row, meeting_row) -> Optional[dict]:
    """The session an upload may write to, from its ``meeting_sessions`` row and its meeting row: none
    when the meeting is gone or carries an api.v1 ``ArtifactDeletion`` stamp (its transcript and
    recordings are deleted, or being deleted, and nothing may write them again)."""
    from ..collector.ports import meeting_is_erased

    if session_row is None or meeting_row is None or meeting_is_erased(meeting_row.data):
        return None
    return {"meeting_id": session_row.meeting_id, "session_uid": session_row.session_uid}


def writable_meeting_data(meeting_row) -> dict:
    """A copy of the ``data`` a recordings write may modify, from the meeting row it holds locked —
    or ``MeetingErased`` when the row is gone or carries an api.v1 ``ArtifactDeletion`` stamp. The
    same rule as ``upload_session``, applied again under the write's own lock: the session lookup
    ran before the upload, and a delete may have stamped the row since."""
    from ..collector.ports import meeting_is_erased
    from .ports import MeetingErased

    if meeting_row is None or meeting_is_erased(meeting_row.data):
        raise MeetingErased(getattr(meeting_row, "id", None))
    return dict(meeting_row.data) if isinstance(meeting_row.data, dict) else {}


class SqlAlchemyRecordingRepo:
    """``RecordingRepo`` over a SQLAlchemy-async ``session_factory`` (``meetings`` /
    ``meeting_sessions``; recordings live in ``meetings.data`` JSONB)."""

    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def find_session(self, session_uid):
        from sqlalchemy import select

        from ..sessions.models import MeetingSession

        async with self._session_factory() as db:
            s = (
                await db.execute(
                    select(MeetingSession).where(MeetingSession.session_uid == session_uid)
                )
            ).scalars().first()
            if not s:
                return None
            return upload_session(s, await self._meeting(db, s.meeting_id))

    async def _meeting(self, db, meeting_id):
        from sqlalchemy import select

        from ..sessions.models import Meeting

        return (
            await db.execute(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
        ).scalars().first()

    async def get_recordings(self, meeting_id):
        async with self._session_factory() as db:
            m = await self._meeting(db, meeting_id)
            data = m.data if isinstance(m.data, dict) else {}
            return list(data.get("recordings", []))

    async def mutate_recordings(self, meeting_id, mutator, *, by_bot=False):
        """Atomic read→modify→write under ONE ``SELECT … FOR UPDATE`` row lock (G3). The lock spans the
        whole mutation (held from the read through commit), so concurrent chunk-upload / finalize calls
        serialize instead of clobbering each other (the old get+put released the lock between).
        An erased meeting raises ``MeetingErased`` before the mutator runs; nothing is committed."""
        from datetime import datetime, timezone

        from sqlalchemy.orm.attributes import flag_modified

        from ..bot_spawn.ports import BOT_WROTE_AT

        async with self._session_factory() as db:
            m = await self._meeting(db, meeting_id)  # SELECT … FOR UPDATE
            data = writable_meeting_data(m)
            recordings = list(data.get("recordings", []))
            new_recordings, result = mutator(recordings)
            data["recordings"] = list(new_recordings)
            if by_bot and m.status == "stopping":
                data[BOT_WROTE_AT] = datetime.now(timezone.utc).isoformat()
            m.data = data
            flag_modified(m, "data")
            await db.commit()
            return result

    async def owner_of(self, meeting_id):
        from sqlalchemy import select

        from ..sessions.models import Meeting

        async with self._session_factory() as db:
            m = (await db.execute(select(Meeting).where(Meeting.id == meeting_id))).scalars().first()
            return m.user_id if m else None

    async def prepare_recording_deletion(self, user_id, recording_id):
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from ..sessions.models import Meeting

        async with self._session_factory() as db:
            meetings = (await db.execute(
                select(Meeting).where(Meeting.user_id == user_id).with_for_update()
            )).scalars().all()
            for meeting in meetings:
                data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
                recordings = list(data.get("recordings") or [])
                recording = next((r for r in recordings if r.get("id") == recording_id), None)
                if recording is None:
                    continue
                if meeting.status not in ("completed", "failed"):
                    return {"error": "conflict"}
                prepared = {
                    **recording, "deletion_pending": True, "meeting_id": meeting.id,
                }
                data["recordings"] = [
                    prepared if r.get("id") == recording_id else r for r in recordings
                ]
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
                return prepared
            return None

    async def list_meeting_recordings(self, user_id):
        from sqlalchemy import select

        from ..sessions.models import Meeting

        async with self._session_factory() as db:
            rows = (
                await db.execute(select(Meeting).where(Meeting.user_id == user_id))
            ).scalars().all()
            out = []
            for m in rows:
                data = m.data if isinstance(m.data, dict) else {}
                for r in data.get("recordings", []):
                    out.append({**r, "meeting_id": m.id})
            return out


    async def list_shared_recordings(self, user_id, member_workspaces=None, *, meeting_id=None):
        """Index-backed like the meetings list's access union (#800): the viewer branch is the
        ``transcript_viewers`` GIN containment, the workspace branch the bound-workspace column; the
        permission (``share_settings.recording``) is then decided per row by ``shared_access``."""
        from sqlalchemy import String, func, literal_column, or_, select
        from sqlalchemy.dialects.postgresql import JSONB

        from ..sessions.models import Meeting
        from .shared_access import may_read_shared_recording

        # Literal-key `->` / `->>`: the exact expressions of ix_meeting_transcript_viewers_gin and the
        # workspace indexes, so the OR plans as a BitmapOr (#1968). `data["k"]` renders the PG14
        # subscript `data['k']` on SQLAlchemy 2.0.54, which no index matches (a seq scan per call).
        viewers = Meeting.data.op("->", return_type=JSONB)(literal_column("'transcript_viewers'"))
        access = [viewers.op("@>")(func.to_jsonb(user_id))]
        if member_workspaces:
            workspace = Meeting.data.op("->>", return_type=String)(literal_column("'workspace_id'"))
            access.append(workspace.in_(list(member_workspaces)))
        stmt = select(Meeting).where(or_(*access), Meeting.user_id != user_id)
        if meeting_id is not None:
            stmt = stmt.where(Meeting.id == int(meeting_id))
        async with self._session_factory() as db:
            rows = (await db.execute(stmt)).scalars().all()
            out = []
            for m in rows:
                data = m.data if isinstance(m.data, dict) else {}
                if may_read_shared_recording(data, user_id, member_workspaces):
                    out.extend({**r, "meeting_id": m.id} for r in data.get("recordings", []))
            return out


def build_production_router(*, database_url: Optional[str] = None):
    """Construct the recordings router with the configured store + SQLAlchemy adapters from env."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from ..db import build_engine
    from .router import build_router

    database_url = database_url or os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/vexa"
    )
    engine = build_engine(database_url)  # #635: env-steered pool
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return build_router(SqlAlchemyRecordingRepo(session_factory), build_storage_from_env())
