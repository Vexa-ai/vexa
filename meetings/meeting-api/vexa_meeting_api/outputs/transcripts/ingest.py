"""Take in one message of the bots' segment stream: store what it says and publish it live.

A message is one of eight kinds (transcript.v1), and each has one handler below; ``ingest`` only
chooses it. Whether the entry may speak for its meeting is decided before it gets here
(``stream_worker.admitted``). What is published is best-effort: the words are stored by then, so a
failed publish is logged and never raised, or the batch would stay unacknowledged and be stored again.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.commands import ActResults
from vexa_meeting_api.machinery.infra.env_flags import env_flag
from vexa_meeting_api.machinery.infra.logs import fault_name, log_event
from vexa_meeting_api.outputs.chat.segments import chat_channel, chat_frame, is_chat
from vexa_meeting_api.outputs.transcripts.open_drafts import is_csrc, is_open_draft, open_drafts
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

Handler = Callable[[TranscriptStore, RedisBus, dict], Awaitable[int]]


async def ingest(store: TranscriptStore, redis: RedisBus, message: dict, *,
                 written_at: Optional[datetime] = None, act_results: Optional[ActResults] = None) -> int:
    """Process one stream message (``{"payload": "<json>"}``). Returns how many segments were
    stored. A malformed message, or one of a kind that has no handler, stores nothing. A store that
    does not answer raises.

    ``written_at``, for a message that is taken again: when the bot wrote it. Only what is still news
    since then is taken in (``_still_news``).

    ``act_results`` keeps what the bot answered to a command it cannot carry out; without it such an
    answer is ignored."""
    data = _decode_payload(message)
    if data is not None and written_at is not None:
        data = await _still_news(store, data, written_at)
    if data is None:
        return 0
    kind = data.get("type", "transcription")
    if kind == "act_result":
        return await _keep_act_result(act_results, data)
    handler = HANDLERS.get(kind) if isinstance(kind, str) else None
    return await handler(store, redis, data) if handler else 0


async def _store_segments(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``transcription``: keep each well-formed segment, then tell everyone who is listening."""
    meeting_id = _meeting_id(data)
    segments = data.get("segments")
    if meeting_id is None or not isinstance(segments, list) or await _erased(store, meeting_id):
        return 0
    stored = await _append_valid_segments(store, meeting_id, segments)
    if not stored:
        return 0
    speaker = stored[0].get("speaker") or ""
    pending = await _pending_drafts(store, meeting_id, stored, speaker)
    native_id, platform = await _native_identity(store, meeting_id, data)
    meeting = {"id": meeting_id, "native_id": native_id, "platform": platform}
    await _publish_live_update(redis, meeting, stored, speaker, pending)
    await _publish_chat_lines(redis, meeting, stored)
    await _append_to_feed(redis, meeting, stored)
    return len(stored)


async def _mark_session_end(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``session_end``: append the end marker to the meeting's feed. Its ``session_uid`` is the
    native id, for display. Stores nothing."""
    meeting_id = _meeting_id(data)
    if meeting_id is None or await _erased(store, meeting_id):
        return 0
    uid = data.get("native_meeting_id") or data.get("uid") or data.get("session_uid") or str(meeting_id)
    try:
        await redis.xadd(_transcript_stream(meeting_id), {"type": "session_end", "session_uid": uid})
    except Exception as e:  # noqa: BLE001 — best-effort
        _log_publish_failure(meeting_id, e)
    return 0


async def _retract_drafts(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``transcript_retract``: delete the drafts the bot withdrew, mark the feed, tell the live
    channel, and give each speaker who lost an open draft their remaining set. Stores nothing."""
    meeting_id = _meeting_id(data)
    seg_ids = data.get("segment_ids")
    if meeting_id is None or not isinstance(seg_ids, list) or not seg_ids:
        return 0
    if await _erased(store, meeting_id):
        return 0
    ids = [str(s) for s in seg_ids if s]
    before = await _live_rows(store, meeting_id) or {}
    withdrawn = [before[sid] for sid in ids if sid in before]
    affected = list(dict.fromkeys(
        r.get("speaker") or "" for r in withdrawn if is_open_draft(r) and not is_csrc(r)))
    try:
        await store.delete_segments(meeting_id, ids)
    except Exception as e:  # noqa: BLE001 — a failed delete still tells the readers
        _log_publish_failure(meeting_id, e)
    remaining = {k: v for k, v in before.items() if k not in set(ids)}
    try:
        await redis.xadd(_transcript_stream(meeting_id), {"type": "retract", "segment_ids": ids})
        await redis.publish(_mutable_channel(meeting_id), json.dumps(
            {"type": "transcript_retract", "meeting": {"id": meeting_id}, "segment_ids": ids}))
        for speaker in affected:
            await redis.publish(_mutable_channel(meeting_id), json.dumps(
                {"type": "transcript", "meeting": {"id": meeting_id}, "speaker": speaker,
                 "confirmed": [], "pending": open_drafts(remaining, speaker), "ts": _now_iso()}))
    except Exception as e:  # noqa: BLE001 — best-effort
        _log_publish_failure(meeting_id, e)
    return 0


async def _report_progress(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``transcription_progress``: how far transcription is behind capture, how long the speaker has
    been quiet, and whether the bot is on its final pass. On the feed only, so a reader can be told
    "catching up" instead of seeing no words."""
    meeting_id = _meeting_id(data)
    if meeting_id is None or await _erased(store, meeting_id):
        return 0
    try:
        await redis.xadd(_transcript_stream(meeting_id), {
            "type": "progress", "backlog_s": _seconds(data.get("backlog_s")),
            "silence_s": _seconds(data.get("silence_s")), "finishing": bool(data.get("finishing")),
        })
    except Exception as e:  # noqa: BLE001 — best-effort
        _log_publish_failure(meeting_id, e)
    return 0


async def _settle_chat_send(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``chat_send_result``: the bot's outcome for one queued chat send. Settles that send, when it
    was sent into this entry's meeting, and nothing else."""
    meeting_id = _meeting_id(data)
    request_id, posted, reason = data.get("id"), data.get("posted"), data.get("reason")
    if meeting_id is None or not isinstance(request_id, str) or not isinstance(posted, bool):
        return 0
    try:
        await redis.settle_chat_send(
            request_id, meeting_id=meeting_id, posted=posted,
            reason=reason if isinstance(reason, str) else None,
        )
    except Exception as e:  # noqa: BLE001 — best-effort
        _log_publish_failure(meeting_id, e)
    return 0


async def _keep_act_result(act_results: Optional[ActResults], data: dict) -> int:
    """``act_result``: the bot could not carry out a command. Kept for whoever sent it; not a word anyone
    said, so it is neither stored nor published with the transcript. A fault never aborts the batch."""
    meeting_id = _meeting_id(data)
    if meeting_id is not None and act_results is not None:
        try:
            await act_results.keep(meeting_id, str(data.get("action") or ""), str(data.get("outcome") or ""))
        except Exception as e:  # noqa: BLE001 — best-effort, like every typed bus message
            _log_publish_failure(meeting_id, e)
    return 0


async def _keep_refusal(store: TranscriptStore, redis: RedisBus, data: dict) -> int:
    """``participant_refused``: somebody asked to be left out. Their name is kept until what they said before is erased,
    after the meeting (``meeting/record/erase_refused.py``). It is no transcript text, so nothing is published. A store
    that does not answer raises, and the entry is taken again."""
    meeting_id, name = _meeting_id(data), data.get("speaker")
    if meeting_id is not None and isinstance(name, str):
        await store.remember_refusal(meeting_id, name)
    return 0


#: transcript.v1 message type -> what is done with it. ``act_result`` is handled in ``ingest``; any other
#: type is ignored.
HANDLERS: dict[str, Handler] = {
    "transcription": _store_segments,
    "transcript": _store_segments,
    "session_end": _mark_session_end,
    "transcript_retract": _retract_drafts,
    "transcription_progress": _report_progress,
    "chat_send_result": _settle_chat_send,
    "participant_refused": _keep_refusal,
}


def _mutable_channel(meeting_id: int) -> str:
    """The pubsub channel the gateway's ``/ws`` follows for one meeting."""
    return f"tc:meeting:{meeting_id}:mutable"


def _transcript_stream(meeting_id: int) -> str:
    """The meeting's transcript feed, which this service alone writes; the copilot worker and the
    terminal read it. Keyed by the meeting's row id: a native id is shared between users and between
    one user's repeated meetings, so a feed keyed by it would show one meeting's words in another."""
    return f"tc:meeting:{meeting_id}"


def _decode_payload(message: dict) -> Optional[dict]:
    """The message's JSON payload, or ``None`` when it is missing or not JSON."""
    raw = message.get("payload")
    if not raw:
        return None
    try:
        return json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except ValueError:
        return None


def _meeting_id(data: dict) -> Optional[int]:
    """The payload's meeting row id, or ``None`` when it carries none."""
    try:
        return int(data.get("meeting_id"))
    except (TypeError, ValueError):
        return None


def _seconds(v: Any) -> Optional[float]:
    return round(float(v), 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


async def _erased(store: TranscriptStore, meeting_id: int) -> bool:
    """Whether the owner deleted this meeting's transcript, so it takes nothing more.

    A failed lookup answers "not erased": refusing would lose the segment for good, and every
    transcript reader checks the deletion stamp itself."""
    try:
        return bool(await store.transcript_erased(meeting_id))
    except Exception as e:  # noqa: BLE001 — the check never aborts the batch
        _log("segment_erased_check_failed", meeting_id=meeting_id, error=fault_name(e))
        return False


async def _append_valid_segments(store: TranscriptStore, meeting_id: int, raw: list) -> list[dict]:
    """Normalize each raw segment and keep the well-formed ones in flight. Returns those kept."""
    stored: list[dict] = []
    for item in raw:
        seg = _coerce_segment(item)
        if seg is not None:
            await store.append_segment(meeting_id, seg)
            stored.append(seg)
    return stored


def _coerce_segment(raw: dict) -> Optional[dict]:
    """One stream segment in the store's shape, or ``None`` when it is malformed.

    A finished segment of no length is dropped. A draft of no length is kept (it is the line being
    spoken) and so is a chat line, which is a point in time by contract."""
    if not isinstance(raw, dict):
        return None
    if raw.get("start") is None or raw.get("end") is None:
        return None
    try:
        start = float(raw["start"])
        end = float(raw["end"])
    except (TypeError, ValueError):
        return None
    completed = bool(raw.get("completed", False))
    source = raw.get("source")
    # Fix inverted timestamps.
    if end < start:
        start, end = end, start
    if completed and end - start < 1e-3 and source != "chat":
        return None
    segment_id = raw.get("segment_id")
    if not segment_id:
        return None
    return {
        "segment_id": segment_id,
        "start": start,
        "end": end,
        "text": raw.get("text") or "",
        "language": raw.get("language"),
        "speaker": raw.get("speaker"),
        # The stable machine identity beside the display name: it tells a Teams per-speaker row apart.
        "speaker_key": raw.get("speaker_key"),
        "completed": completed,
        "source": source,
        "absolute_start_time": raw.get("absolute_start_time"),
        "absolute_end_time": raw.get("absolute_end_time"),
        "updated_at": _now_iso(),
    }


async def _pending_drafts(store: TranscriptStore, meeting_id: int, stored: list[dict],
                          speaker: str) -> list[dict]:
    """The drafts a live update carries: this entry's own, or, with ``VEXA_LIVE_FULL_DRAFTS``, the
    speaker's every open draft plus this entry's drafts of other speakers. An entry of Teams
    per-speaker rows always carries its own: that lane sends its own snapshot."""
    own = [s for s in stored if not s["completed"]]
    live = None if any(is_csrc(s) for s in stored) else await _live_rows(store, meeting_id)
    if live is None:
        return own
    rows = {**live, **{s["segment_id"]: s for s in stored}}
    return open_drafts(rows, speaker) + [
        s for s in own if (s.get("speaker") or "") != speaker and (s.get("text") or "").strip()]


async def _live_rows(store: TranscriptStore, meeting_id: int) -> Optional[dict]:
    """The segments in flight by id, or ``None`` when ``VEXA_LIVE_FULL_DRAFTS`` is off, the store
    has no reader for them, or the read fails."""
    fn = getattr(store, "live_rows", None)
    if fn is None or not env_flag("VEXA_LIVE_FULL_DRAFTS", default=False):
        return None
    try:
        rows = await fn(meeting_id)
    except Exception as e:  # noqa: BLE001 — the fallback is the entry's own drafts
        _log_publish_failure(meeting_id, e)
        return None
    return rows if isinstance(rows, dict) else None


async def _still_news(store: TranscriptStore, data: dict, written_at: datetime) -> Optional[dict]:
    """A message taken again, without what the meeting has moved past, or ``None``.

    Newer messages may have been stored while this one waited. A finished segment stays out when it
    was stored or withdrawn after this message was written. A draft always stays out: it was a line
    being spoken, its finished form may carry another id, and both would show the words twice. A
    withdrawal leaves alone a segment stored finished after it. A progress report describes a moment
    that is over."""
    kind = data.get("type", "transcription")
    if kind == "transcription_progress":
        return None
    meeting_id, segments = _meeting_id(data), data.get("segments")
    withdrawn = data.get("segment_ids")
    if kind == "transcript_retract" and meeting_id is not None and isinstance(withdrawn, list):
        ids = [str(i) for i in withdrawn if i]
        known = await store.changed_after(meeting_id, ids, written_at)
        return {**data, "segment_ids": [i for i in ids if i not in known]}
    if kind not in ("transcription", "transcript") or meeting_id is None or not isinstance(segments, list):
        return data
    finished = [s for s in segments
                if isinstance(s, dict) and s.get("segment_id") and (s.get("completed") or is_chat(s))]
    known = await store.changed_after(meeting_id, [str(s["segment_id"]) for s in finished], written_at)
    return {**data, "segments": [s for s in finished if str(s["segment_id"]) not in known]}


async def _native_identity(store: TranscriptStore, meeting_id: int,
                           data: dict) -> "tuple[Optional[str], Optional[str]]":
    """``(native_meeting_id, platform)`` for display: what the bot stamped on the payload, the
    store's mapping for whichever part it did not stamp."""
    native_id, platform = data.get("native_meeting_id"), data.get("platform")
    if native_id and platform:
        return native_id, platform
    known = await _resolve_native(store, meeting_id)
    if known:
        native_id, platform = native_id or known[0], platform or known[1]
    return native_id, platform


async def _resolve_native(store: TranscriptStore, meeting_id: int) -> Optional["tuple[str, str]"]:
    """The store's ``(native_id, platform)`` for a meeting, or ``None``: a miss leaves the id out."""
    fn = getattr(store, "native_for", None)
    if fn is None:
        return None
    try:
        return await fn(meeting_id)
    except Exception:  # noqa: BLE001 — best-effort
        return None


async def _publish_live_update(redis: RedisBus, meeting: dict, stored: list[dict], speaker: str,
                               pending: list[dict]) -> None:
    """One ``{type: "transcript", meeting, speaker, confirmed, pending, ts}`` on the live channel:
    finished segments under ``confirmed``, drafts under ``pending``."""
    try:
        await redis.publish(_mutable_channel(meeting["id"]), json.dumps({
            "type": "transcript", "meeting": meeting, "speaker": speaker,
            "confirmed": [s for s in stored if s["completed"]], "pending": pending, "ts": _now_iso(),
        }))
    except Exception as e:  # noqa: BLE001 — best-effort
        _log_publish_failure(meeting["id"], e)


async def _publish_chat_lines(redis: RedisBus, meeting: dict, stored: list[dict]) -> None:
    """Each captured chat line again as a ws.v1 ``chat_message`` frame on the meeting's chat channel."""
    for seg in filter(is_chat, stored):
        try:
            await redis.publish(chat_channel(meeting["id"]), json.dumps(chat_frame(
                seg, meeting_id=meeting["id"], native_id=meeting["native_id"], platform=meeting["platform"])))
        except Exception as e:  # noqa: BLE001 — best-effort
            _log_publish_failure(meeting["id"], e)


async def _append_to_feed(redis: RedisBus, meeting: dict, stored: list[dict]) -> None:
    """Each stored segment with text onto the meeting's feed, in order, drafts included."""
    shown_id = meeting["native_id"] or str(meeting["id"])
    for seg in stored:
        if not (seg.get("text") or "").strip():
            continue
        try:
            await redis.xadd(_transcript_stream(meeting["id"]), _feed_entry(shown_id, seg))
        except Exception as e:  # noqa: BLE001 — best-effort
            _log_publish_failure(meeting["id"], e)


def _feed_entry(native: str, seg: dict) -> dict:
    """One segment as the feed carries it: a ``transcription`` envelope holding that one segment."""
    raw = float(seg.get("start") or 0.0)
    end = float(seg.get("end") or raw)
    return {
        "type": "transcription", "session_uid": native, "meeting_id": native,
        "segments": [{
            "speaker": seg.get("speaker") or "Speaker", "text": (seg.get("text") or "").strip(),
            "start": round(raw, 1), "end": round(max(raw, end), 1),
            "abs_start_ms": round(raw * 1000),
            "absolute_start_time": seg.get("absolute_start_time"),
            "completed": bool(seg.get("completed")), "language": seg.get("language") or "en",
            "segment_id": seg.get("segment_id"),
        }],
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _log_publish_failure(meeting_id: int, e: Exception) -> None:
    _log("segment_publish_failed", meeting_id=meeting_id, error=str(e))


def _log(event: str, **fields: Any) -> None:
    """A warning on the ``collector.ingest`` span. A log that cannot be written stops nothing."""
    try:
        log_event(event, audience="system", level="warning", span="collector.ingest", fields=fields)
    except Exception:  # noqa: BLE001
        pass
