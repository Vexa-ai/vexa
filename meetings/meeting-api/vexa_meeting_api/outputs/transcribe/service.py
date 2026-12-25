"""Deferred transcription from the recording (#525), the pure flow over ports.

A completed meeting with a master recording gains transcript rows on demand:
resolve the master via the recordings seam, POST it to the STT service, normalize
the detected language to its ISO-639-1 code (#355), store rows through the
collector's durable-write seam. Every failure is a typed ``TranscribeFault``,
never a silent ``[]`` (#355).
"""
from __future__ import annotations

import asyncio
import math
from contextlib import asynccontextmanager
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.spawn.language_catalog import CATALOG
from vexa_meeting_api.outputs.transcribe.ports import EveryMaster, SttTranscriber, Versions
from vexa_meeting_api.outputs.transcribe.speakers import with_names


class TranscribeFault(Exception):
    """A typed refusal/failure of the deferred-transcribe flow.

    ``kind`` is the machine-readable reason the router maps to an HTTP status:
    ``not_found`` · ``not_completed`` · ``no_recording`` · ``already_transcribed`` ·
    ``already_running`` · ``speaker_erased`` · ``speaker_refused`` · ``too_many_runs`` · ``busy`` · ``own_backend`` ·
    ``no_segments`` · ``empty_result`` ·
    ``changed`` · ``not_kept`` · ``no_previous`` ·
    ``provider_rejected`` · ``unavailable`` · ``stt_unconfigured``.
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


def _rows(segments: list, language: Optional[str], offset: float, first: int) -> list[dict]:
    """The backend's segments as transcript rows. One without words, or without a span of time that
    runs forward, is left out: it could not be placed in the transcript."""
    rows = []
    for i, seg in enumerate(segments, first):
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "")
        try:
            start, end = float(seg["start"]), float(seg["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not text.strip() or not 0 <= start <= end < math.inf:
            continue
        start, end = start + offset, end + offset
        rows.append({
            "segment_id": f"deferred:{i}:{start:.3f}",
            "start": start,
            "end": end,
            "text": text,
            "language": language,
            "source": "deferred",
        })
    return rows


# Per process; across processes the store holds the meeting (``_held``).
_IN_FLIGHT: set[int] = set()
#: A run holds a whole recording in memory, so a process takes this many at once.
MAX_IN_FLIGHT = 2

#: How long one run may take, waits for a busy backend included: under the gateway's own deadline for
#: this route (660 s), so a caller reads a typed refusal and not the edge's timeout.
TOTAL_SEC = 630
#: How long a run holds its meeting when its process died: past TOTAL_SEC, with room for the write.
RUN_LEASE_SEC = 720

# Statuses whose recording is final. Anything earlier (active/awaiting/...) would transcribe
# a PARTIAL master (finalize-on-read is deliberately re-assemblable mid-recording, #768) and
# then block the full run for good: a meeting that has a transcript is refused.
_TERMINAL_STATUSES = frozenset({"completed", "failed"})


async def transcribe_meeting(
    *,
    store: Any,
    stt: SttTranscriber,
    resolve_master: Callable[[int], Awaitable[Optional[bytes]]],
    user_id: int,
    meeting_id: int,
    language: Optional[str] = None,
    every_master: Optional[EveryMaster] = None,
    versions: Optional[Versions] = None,
    replace: bool = False,
) -> dict:
    """Transcribe a completed meeting's master recording into transcript rows.

    ``every_master`` and ``versions`` are given where transcribing again is switched on. The run then takes the meeting
    in the database, covers every recording of it, and stores its result by replacing the transcript,
    which is kept as the previous version and gives the new rows their speakers; ``replace`` allows that for a meeting which already has one.

    Returns ``{"meeting_id", "segments_stored", "language"}``. Raises
    ``TranscribeFault`` for every refusal, the router owns the HTTP mapping.
    """
    # OWNER-only: transcription incurs STT cost, writes rows into the meeting, and uses up
    # the one run a meeting gets. Those are the owner's to decide, so the read-tier ACL that admits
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

    if await store.speaker_was_erased(meeting_id):
        raise _speaker_erased(meeting_id)

    doc = await store.get_transcript_by_id(user_id, meeting_id)
    if doc is None:
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    spoken = _speech(doc)
    if spoken and not (replace and every_master):
        # A meeting with transcript rows is refused, typed.
        raise TranscribeFault(
            "already_transcribed",
            f"meeting {meeting_id} already has {len(spoken)} transcript segments",
        )

    if meeting_id in _IN_FLIGHT:
        # The check above alone is check-then-act across a minutes-long STT await: a concurrent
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
        if every_master:
            return await _transcribe_held(
                store=store, stt=stt, every_master=every_master, versions=versions, user_id=user_id,
                meeting_id=meeting_id, language=language, replace=replace,
            )
        return await _transcribe_first(
            store=store, stt=stt, resolve_master=resolve_master, user_id=user_id,
            meeting_id=meeting_id, language=language,
        )
    finally:
        _IN_FLIGHT.discard(meeting_id)


def _speaker_erased(meeting_id: int) -> TranscribeFault:
    """The recording still has the voice, and the words of everybody in it would be written down again."""
    return TranscribeFault("speaker_erased", f"meeting {meeting_id} {_NOT_STARTED['speaker_erased']}")


def _speech(doc: dict) -> list:
    """The transcript's spoken segments: captured chat lines are not speech."""
    return [s for s in doc.get("segments") or [] if s.get("source") != "chat"]


_NOT_STARTED = {
    "not_found": "was not found for this user",
    "not_completed": "is live again; retry after it ends",
    "already_running": "is being transcribed already",
    "speaker_erased": "had one person's words taken out of its transcript; transcribing the recording again "
                      "would bring them back",
    "speaker_refused": "has somebody who asked to be left out, and their words are not erased yet; retry in a minute",
    "too_many_runs": "was transcribed too often in the last 24 hours; try again later",
    "unsaved": "still has live segments to be stored; retry in a minute",
}


@asynccontextmanager
async def _held(store: Any, user_id: int, meeting_id: int, *, counted: bool = True):
    """The meeting taken for one change of its transcript. A change that ends early is recorded as failed."""
    start = await store.start_transcription_run(user_id, meeting_id, lease_sec=RUN_LEASE_SEC, counted=counted)
    refused = start.get("refused")
    if refused:
        raise TranscribeFault("not_completed" if refused == "unsaved" else refused,
                              f"meeting {meeting_id} {_NOT_STARTED[refused]}")
    try:
        yield start["run_id"]
    except BaseException as e:
        await store.fail_transcription_run(
            meeting_id, start["run_id"], e.kind if isinstance(e, TranscribeFault) else "interrupted")
        raise


async def _transcribe_held(
    *,
    store: Any,
    stt: SttTranscriber,
    every_master: EveryMaster,
    versions: Versions,
    user_id: int,
    meeting_id: int,
    language: Optional[str],
    replace: bool,
) -> dict:
    async with _held(store, user_id, meeting_id) as run_id:
        # Read again now that no other run can write: one may have finished since the caller's check.
        kept = await store.speech_rows(meeting_id)
        if kept["rows"] and not replace:
            raise TranscribeFault("already_transcribed", f"meeting {meeting_id} has a transcript already")
        segments, lang, clock = [], None, None
        try:
            async with asyncio.timeout(TOTAL_SEC):
                async for offset, clock, audio in every_master(meeting_id):
                    result = await stt.transcribe(audio, language=language)
                    rows, spoken_lang = _segments_of(result, language, offset=offset, first=len(segments))
                    segments += rows
                    lang = lang or spoken_lang
        except TimeoutError:
            raise TranscribeFault(
                "unavailable", f"the recording was not transcribed within {TOTAL_SEC}s",
            ) from None
        if kept["rows"] and not segments:
            raise TranscribeFault(
                "empty_result", "the backend found no speech in the recording; the transcript is unchanged",
            )
        await _swap(store, versions, user_id, meeting_id, run_id, kept,
                    _on_the_clock(segments, clock, kept))
    return {"meeting_id": meeting_id, "segments_stored": len(segments), "language": lang}


def _on_the_clock(segments: list, clock: Optional[float], kept: dict) -> list:
    """The new rows at the epoch seconds they were said, as live rows are stored, named after the rows they
    replace. ``clock`` is when the first recording started. Without it the rows keep their offsets, which
    are read as counting from the meeting's start, and get no names."""
    if clock is None:
        return segments
    return with_names([{**s, "start": s["start"] + clock, "end": s["end"] + clock} for s in segments], kept)


async def restore_transcript(*, store: Any, versions: Versions, user_id: int, meeting_id: int) -> dict:
    """Put the previous transcript back. The present one takes its place as the previous version, so a
    second call undoes the first."""
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        kept = await store.speech_rows(meeting_id)
        previous = kept["run"].get("previous")
        if not previous:
            raise TranscribeFault("no_previous", f"meeting {meeting_id} has no previous transcript")
        rows = await versions.read(user_id, meeting_id, previous["id"])
        await _swap(store, versions, user_id, meeting_id, run_id, kept, rows, restored=True)
    return {"meeting_id": meeting_id, "segments_stored": len(rows), "restored": True}


async def _swap(store: Any, versions: Versions, user_id: int, meeting_id: int, run_id: str, kept: dict,
                segments: list, **outcome) -> None:
    """Replace the speech rows ``kept`` with ``segments``, once ``kept`` is safe in storage."""
    if kept["rows"]:
        await versions.keep(user_id, meeting_id, run_id, kept["rows"])
        outcome["previous"] = {"id": run_id, "segments": len(kept["rows"])}
    refused = await store.replace_transcript(
        meeting_id, run_id, segments, replaced=kept["rows"], outcome=outcome)
    if refused:
        # Also what removes a version written while the meeting was being erased.
        await versions.drop(user_id, meeting_id, run_id)
        raise TranscribeFault(refused, f"meeting {meeting_id} was deleted, went live or changed meanwhile")
    old = kept["run"].get("previous")
    if kept["rows"] and old:
        # That one by name: the next change may have kept its own version already.
        await versions.drop(user_id, meeting_id, old["id"])


async def _transcribe_first(
    *,
    store: Any,
    stt: SttTranscriber,
    resolve_master: Callable[[int], Awaitable[Optional[bytes]]],
    user_id: int,
    meeting_id: int,
    language: Optional[str],
) -> dict:
    """The transcript of a meeting that has none. The meeting is held across every process while the run lasts,
    so a second request meanwhile sends nothing to the backend. The run is outside the daily bound, as the first
    transcript always was; one that found no words, or failed, may be asked for again. A meeting that had one
    person's words taken out, or whose erase somebody asked for, is not transcribed from its recording: the voice
    is still in it."""
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        if await store.speaker_was_erased(meeting_id):
            raise _speaker_erased(meeting_id)
        if (await store.speech_rows(meeting_id))["rows"]:
            raise TranscribeFault("already_transcribed", f"meeting {meeting_id} has a transcript already")
        try:
            # Within the hold's lease, so no second run can start while this one may still write.
            async with asyncio.timeout(TOTAL_SEC):
                audio = await resolve_master(meeting_id)
                if audio is None:
                    raise TranscribeFault(
                        "no_recording",
                        f"meeting {meeting_id} has no finalized master recording (recording disabled or empty)",
                    )
                segments, lang = _segments_of(await stt.transcribe(audio, language=language), language)
        except TimeoutError:
            raise TranscribeFault(
                "unavailable", f"the recording was not transcribed within {TOTAL_SEC}s",
            ) from None
        # A person's words taken out while the backend was working: the answer has their voice. An erase after this
        # look ends the run, and the write below is refused.
        if await store.speaker_was_erased(meeting_id):
            raise _speaker_erased(meeting_id)
        refused = await store.replace_transcript(meeting_id, run_id, segments, replaced=[], outcome={})
        if refused:
            # Deleted, a person's words taken out while the backend was working, or the step that fills silent
            # parts (gap_words) stored words: nothing is written back.
            if await store.speaker_was_erased(meeting_id):
                raise _speaker_erased(meeting_id)
            raise TranscribeFault("already_transcribed" if refused == "changed" else refused,
                                  f"meeting {meeting_id} was deleted or got a transcript meanwhile")
    return {"meeting_id": meeting_id, "segments_stored": len(segments), "language": lang}


def _segments_of(result: dict, language: Optional[str], *, offset: float = 0.0,
                 first: int = 0) -> "tuple[list[dict], Optional[str]]":
    """One backend answer → its transcript segments, ``offset`` seconds later and numbered from
    ``first``, and their language."""
    if not isinstance(result.get("segments"), list):
        # The ABSENT key means response_format=verbose_json was not honored
        # (#355). A present-but-empty list is legitimate silence, not this fault.
        raise TranscribeFault(
            "no_segments",
            "provider returned no segments[], response_format=verbose_json not honored "
            "by the transcription backend",
        )

    lang = normalize_language(result.get("language") or language)
    return _rows(result["segments"], lang, offset, first), lang
