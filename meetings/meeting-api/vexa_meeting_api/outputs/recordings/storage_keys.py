"""Where a recording's objects lie in object storage, and which store holds them."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.outputs.recordings.media import RECORDING_MEDIA_FORMATS, RECORDING_MEDIA_TYPES


def store_of(label: Optional[str]) -> str:
    """The store a ``STORAGE_BACKEND`` value or a ``storage_backend`` label names: ``azure``, ``gcs``,
    or ``s3`` for every other one, an absent label included (all of them meant the S3-compatible
    store, the only one there was)."""
    name = str(label or "").strip().lower()
    return name if name in ("azure", "gcs") else "s3"


def recording_stores(recording: dict) -> set[str]:
    """Every store that holds bytes of ``recording``, from its media files' labels."""
    stores: set[str] = set()
    for mf in recording.get("media_files") or []:
        if isinstance(mf, dict):
            stores.add(store_of(mf.get("storage_backend")))
            stores.update(store_of(label) for label in mf.get("earlier_stores") or [])
    return stores


def chunk_storage_key(
    *, user_id: int, recording_id: int, session_uid: str, media_type: str, media_format: str,
    chunk_seq: int,
) -> str:
    """The object key for one uploaded chunk (parent's scheme — ``media_type`` in the path keeps
    audio/video from colliding at ``chunk_seq=0``). ``media_type`` and ``media_format`` MUST be in
    ``RECORDING_MEDIA_TYPES`` / ``RECORDING_MEDIA_FORMATS``."""
    if media_type not in RECORDING_MEDIA_TYPES:
        raise ValueError(f"unknown recording media_type; known: {list(RECORDING_MEDIA_TYPES)}")
    if media_format not in RECORDING_MEDIA_FORMATS:
        raise ValueError(f"unknown recording media_format; known: {list(RECORDING_MEDIA_FORMATS)}")
    return (
        f"recordings/{user_id}/{recording_id}/{session_uid}/{media_type}/"
        f"{chunk_seq:06d}.{media_format}"
    )


def master_storage_key(chunk_key: str, media_format: str) -> str:
    """The master object key for a recording's media file — ``<chunk-prefix>/master.<fmt>`` (the
    finalizer's ``_chunk_prefix(storage_path) + '/master.<fmt>'``)."""
    prefix = chunk_key.rsplit("/", 1)[0]
    return f"{prefix}/master.{media_format}"


def master_key(*, user_id: int, recording_id: int, session_uid: str, media_type: str, media_format: str) -> str:
    """The master object key of a recording that arrives whole, with no chunks (an imported one): the
    same place ``master_storage_key`` gives a recording joined from its chunks."""
    return f"recordings/{user_id}/{recording_id}/{session_uid}/{media_type}/master.{media_format}"
