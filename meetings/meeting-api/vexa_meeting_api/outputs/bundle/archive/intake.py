"""How an upload is taken in: bounded in size, and only so many at once."""
from __future__ import annotations

import tempfile
import threading
from typing import AsyncIterator, BinaryIO, Optional

from vexa_meeting_api.outputs.bundle.archive.limits import MAX_CONCURRENT_INTAKES, SPOOL_IN_MEMORY_BYTES
from vexa_meeting_api.outputs.bundle.archive.refusal import BundleRefused


async def spool(chunks: AsyncIterator[bytes], cap: int, declared: Optional[str] = None) -> BinaryIO:
    """The upload as a seekable temporary file — in memory up to ``SPOOL_IN_MEMORY_BYTES``, on disk
    past it — refused (``too_large``) on the declared length first, then on the bytes actually
    received, so a client that lies about Content-Length is cut off too. The caller closes it."""
    if declared and declared.isdigit() and int(declared) > cap:
        raise BundleRefused("too_large", f"the upload is {declared} bytes (max {cap})")
    out = tempfile.SpooledTemporaryFile(max_size=SPOOL_IN_MEMORY_BYTES)
    received = 0
    try:
        async for chunk in chunks:
            received += len(chunk)
            if received > cap:
                raise BundleRefused("too_large", f"the upload exceeds {cap} bytes")
            out.write(chunk)
    except BaseException:
        out.close()
        raise
    out.seek(0)
    return out


class IntakeSlots:
    """At most ``limit`` archives read at once in this process. A caller past the limit is refused
    (``busy``) at once rather than queued: a queue of half-received uploads is the same memory and
    disk the limit exists to bound."""

    def __init__(self, limit: Optional[int] = None):
        self.limit = MAX_CONCURRENT_INTAKES if limit is None else limit
        self._held = 0
        self._lock = threading.Lock()

    def __enter__(self) -> "IntakeSlots":
        with self._lock:
            if self._held >= self.limit:
                raise BundleRefused("busy", f"this server is already reading {self.limit} archives; retry shortly")
            self._held += 1
        return self

    def __exit__(self, *exc) -> None:
        with self._lock:
            self._held -= 1
