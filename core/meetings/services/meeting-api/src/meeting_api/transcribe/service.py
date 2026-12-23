"""Deferred transcription from the recording (#525 C1), the pure flow over ports.

A completed meeting with a master recording gains transcript rows on demand:
resolve the master via the recordings seam, POST it to the STT service, normalize
the detected language to ISO-639-1 (#355 defect 3), store rows through the
collector's durable-write seam. Every failure is a typed ``TranscribeFault``,
never a silent ``[]`` (#355 defects 1 and 2; P18).
"""
from __future__ import annotations

import math
from typing import Any, Awaitable, Callable, Optional

from ..bot_spawn.language_catalog import CATALOG
from .ports import SttTranscriber


class TranscribeFault(Exception):
    """A typed refusal/failure of the deferred-transcribe flow.

    ``kind`` is the machine-readable reason the router maps to an HTTP status:
    ``not_found`` · ``not_completed`` · ``no_recording`` · ``already_transcribed`` ·
    ``already_running`` · ``busy`` · ``own_backend`` · ``no_segments`` · ``provider_rejected`` ·
    ``unavailable`` · ``stt_unconfigured``.
    ``status`` and ``provider_code`` are the backend's HTTP status and error code (``model_not_found``),
    so the caller sees why; the backend's own text goes only to the log.
    """

    def __init__(
        self,
        kind: str,
        detail: str = "",
        *,
        status: Optional[int] = None,
        provider_code: Optional[str] = None,
    ):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail
        self.status = status
        self.provider_code = provider_code


#: Backends name the language in full ("English") or by code; the sealed language catalog has both.
_CODES = frozenset(l["code"] for l in CATALOG["languages"])
_CODE_OF_NAME = {l["name"].lower(): l["code"] for l in CATALOG["languages"]}


def normalize_language(value: Optional[str]) -> Optional[str]:
    """A backend's language value as the catalog's code (``en``), or None when the catalog lists
    neither such a code nor such a name. Rows and their readers hold codes only."""
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    return v if v in _CODES else _CODE_OF_NAME.get(v)


def _rows(segments: list, language: Optional[str]) -> list[dict]:
    """The backend's segments as transcript rows. One without words, or without a span of time that
    runs forward, is left out: it could not be placed in the transcript."""
    rows = []
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "")
        try:
            start, end = float(seg["start"]), float(seg["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not text.strip() or not 0 <= start <= end < math.inf:
            continue
        rows.append({
            "segment_id": f"deferred:{i}:{start:.3f}",
            "start": start,
            "end": end,
            "text": text,
            "language": language,
            "source": "deferred",
        })
    return rows


# Per process: two replicas asked for one meeting at the same moment can both run it.
_IN_FLIGHT: set[int] = set()
#: A run holds a whole recording in memory, so a process takes this many at once.
MAX_IN_FLIGHT = 2

# Statuses whose recording is final. Anything earlier (active/awaiting/...) would transcribe
# a PARTIAL master (finalize-on-read is deliberately re-assemblable mid-recording, #768) and
# then 409-block the full run forever via the Q2 conflict check.
_TERMINAL_STATUSES = frozenset({"completed", "failed"})


async def transcribe_meeting(
    *,
    store: Any,
    stt: SttTranscriber,
    resolve_master: Callable[[int], Awaitable[Optional[bytes]]],
    user_id: int,
    meeting_id: int,
    language: Optional[str] = None,
) -> dict:
    """Transcribe a completed meeting's master recording into transcript rows.

    Returns ``{"meeting_id", "segments_stored", "language"}``. Raises
    ``TranscribeFault`` for every refusal, the router owns the HTTP mapping.
    """
    # OWNER-only: transcription incurs STT cost, writes rows into the meeting, and consumes
    # the single Q2-permitted run, owner-tier mutations, so the read-tier ACL that admits
    # transcript-share viewers and workspace members is not enough. ``shared`` is the store's
    # own owner test (user_id mismatch).
    rows = await store.list_meetings(user_id, meeting_id=meeting_id, slim=True)
    row = rows[0] if rows else None
    if row is None or row.get("shared"):
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    if row.get("status") not in _TERMINAL_STATUSES:
        raise TranscribeFault(
            "not_completed",
            f"meeting {meeting_id} is {row.get('status')!r}, a transcript from a still-running "
            "recording would be partial and would block the full run; retry after the meeting ends",
        )

    doc = await store.get_transcript_by_id(user_id, meeting_id)
    if doc is None:
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    spoken = [s for s in doc.get("segments") or [] if s.get("source") != "chat"]
    if spoken:
        # A meeting with transcript rows is refused, typed. Its captured chat lines are not speech.
        raise TranscribeFault(
            "already_transcribed",
            f"meeting {meeting_id} already has {len(spoken)} transcript segments",
        )

    if meeting_id in _IN_FLIGHT:
        # The Q2 check alone is check-then-act across a minutes-long STT await: a concurrent
        # second run would double-spend the provider. Refuse it while the first is running.
        raise TranscribeFault(
            "already_running", f"a transcription of meeting {meeting_id} is already in progress",
        )
    if len(_IN_FLIGHT) >= MAX_IN_FLIGHT:
        raise TranscribeFault(
            "busy", f"this server is transcribing {MAX_IN_FLIGHT} recordings already",
        )
    _IN_FLIGHT.add(meeting_id)
    try:
        return await _transcribe_locked(
            store=store, stt=stt, resolve_master=resolve_master,
            meeting_id=meeting_id, language=language,
        )
    finally:
        _IN_FLIGHT.discard(meeting_id)


async def _transcribe_locked(
    *,
    store: Any,
    stt: SttTranscriber,
    resolve_master: Callable[[int], Awaitable[Optional[bytes]]],
    meeting_id: int,
    language: Optional[str],
) -> dict:
    audio = await resolve_master(meeting_id)
    if audio is None:
        raise TranscribeFault(
            "no_recording",
            f"meeting {meeting_id} has no finalized master recording (recording disabled or empty)",
        )

    result = await stt.transcribe(audio, language=language)
    if not isinstance(result.get("segments"), list):
        # The ABSENT key means response_format=verbose_json was not honored (#355
        # defect 2). A present-but-empty list is legitimate silence, not this fault.
        raise TranscribeFault(
            "no_segments",
            "provider returned no segments[], response_format=verbose_json not honored "
            "by the transcription backend",
        )

    lang = normalize_language(result.get("language") or language)
    segments = _rows(result["segments"], lang)
    if await store.transcript_erased(meeting_id):
        # Deleted while the backend was working: nothing is written back.
        raise TranscribeFault("not_found", f"meeting {meeting_id} was deleted")
    await store.upsert_segments(meeting_id, segments)
    return {"meeting_id": meeting_id, "segments_stored": len(segments), "language": lang}
