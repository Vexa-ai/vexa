"""Segment ingestion — the deterministic unit behind the collector's redis-stream worker.

The deployed collector runs a background loop (``collector/consumer.py`` XREADGROUP →
``collector/processors.py``) that drains the ``transcription_segments`` stream, persists each
segment, and (with the bot's live path) publishes change-only updates to
``tc:meeting:{id}:mutable`` (``services/redis.md`` — the pubsub the gateway ``/ws`` fans in).

This carve splits that into a pure, explicitly-driven core:

  * ``ingest(store, redis, message)`` — process ONE stream message: parse the JSON ``payload``,
    append each valid segment to the store, publish one ``:mutable`` update per meeting. Returns
    the number of segments persisted.
  * ``consume_segments(store, redis, ...)`` — drain a batch from the bus (``read_segments`` →
    ``ingest`` each → ``ack``). No background loop: the eval calls this explicitly, like the
    runtime scheduler's ``tick()`` — same in ⇒ same out.

A ``source:'chat'`` segment is additionally published as a ws.v1 ``chat_message`` frame on
``va:meeting:{id}:chat`` (``chat.py``).

The ``:mutable`` payload mirrors the bot's live publisher
(``services/vexa-bot_new/src/adapters/transcript-redis.ts``):
``{type:"transcript", meeting:{id}, speaker, confirmed, pending, ts}``.
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import re
import socket
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.commands import ActResults
from vexa_meeting_api.machinery.infra.env_flags import env_flag
from vexa_meeting_api.outputs.transcripts import segment_entry
from vexa_meeting_api.outputs.chat.segments import chat_channel, chat_frame, is_chat
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

# Stream / consumer-group defaults (parent ``collector/config.py``).
STREAM_NAME = "transcription_segments"
CONSUMER_GROUP = "collector_group"
# #636: the consumer name must be UNIQUE per replica, else every meeting-api pod joins the group
# under one identity and a crashed pod's delivered-but-un-acked batch is orphaned forever (no peer
# can distinguish — or reclaim — it). Derive it from pod identity: in k8s the pod name IS the
# hostname, so ``collector-<hostname>`` is distinct per replica; keep ``COLLECTOR_CONSUMER_NAME`` as
# an explicit override (and to pin a deterministic name in single-process tests).
CONSUMER_NAME = os.environ.get("COLLECTOR_CONSUMER_NAME") or f"collector-{socket.gethostname()}"
# #636: how long a delivered-but-un-acked entry must sit idle before another replica may reclaim it.
# The gate is what keeps reclaim from STEALING a live peer's in-flight batch (which is pending only
# for the sub-second between XREADGROUP and XACK) — only a genuinely orphaned batch idles past this.
RECLAIM_MIN_IDLE_MS = int(os.environ.get("COLLECTOR_RECLAIM_MIN_IDLE_MS", "60000"))
# #660: how long an ABANDONED consumer (a per-recreate ``collector-<hostname>`` ghost) may sit in the
# group before the reclaim sweep prunes it. A container recreate mints a NEW consumer name and leaves
# the old one in ``collector_group`` forever (pending 0, never read again) — nothing else removes it.
# The floor is set WELL above RECLAIM_MIN_IDLE_MS (default 30 min) so a merely-quiet LIVE replica —
# which re-registers on its very next XREADGROUP — is never mistaken for a ghost. The ``pending == 0``
# guard is the load-bearing safety: a consumer still holding an in-flight batch is NEVER pruned.
CONSUMER_TTL_MS = int(os.environ.get("COLLECTOR_CONSUMER_TTL_MS", str(30 * 60 * 1000)))


def _mutable_channel(meeting_id: int) -> str:
    """The pubsub channel the gateway ``/ws`` subscribes to (``services/redis.md``)."""
    return f"tc:meeting:{meeting_id}:mutable"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _coerce_segment(raw: dict) -> Optional[dict]:
    """Validate + normalize one stream segment into the store's segment shape, or ``None`` when
    it is malformed (missing start/end/segment_id, or a zero-length COMPLETED segment) — the parent's
    ``process_stream_message`` segment filtering."""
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
    # Drop ~zero-length COMPLETED segments (garbage finals). A pending DRAFT (completed=False) legitimately
    # has no end yet — `start == end` is its in-progress placeholder — so it MUST pass: it is the live
    # "being spoken" text the dashboard renders as a pending draft (filtering it left transcripts
    # confirmed-only, with no live in-progress text). A `chat` segment (transcript.v1 Source) is a
    # legitimate POINT-IN-TIME event — start == end by contract — so it passes too.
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
        # transcript.v1 carries a stable machine identity independently from the mutable display
        # name. Preserve it in the live hash so downstream policy can distinguish Teams CSRC rows
        # without parsing human labels or widening behavior for every source='merged' producer.
        "speaker_key": raw.get("speaker_key"),
        "completed": completed,
        "source": source,
        "absolute_start_time": raw.get("absolute_start_time"),
        "absolute_end_time": raw.get("absolute_end_time"),
        "updated_at": _now_iso(),
    }


def _transcript_stream(meeting_id: int) -> str:
    """The per-meeting transcript STREAM the collector owns as SINGLE writer (P23) — read by the copilot
    worker (``serve_meeting``) and the terminal live SSE.

    P0 (cross-tenant leak fix): keyed by the meetings-domain numeric ROW id, NOT the native meeting id.
    The native id is NOT unique — it collides across DIFFERENT users (a shared ``tc:meeting:{native}``
    leaked one user's transcript to another) AND across ONE user's repeated meeting rows. The row id is
    unique per (user, platform, native, run), so ``tc:meeting:{meeting_id}`` isolates every meeting. The
    native id still rides in the wire payload for display (``_to_native_wire``)."""
    return f"tc:meeting:{meeting_id}"


def _to_native_wire(native: str, seg: dict) -> dict:
    """Shape ONE persisted segment into the per-segment wire the native feed carries — a
    ``transcription`` envelope with a single segment, exactly the shape the worker + terminal SSE consume."""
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


async def _resolve_native(store: TranscriptStore, meeting_id: int) -> Optional["tuple[str, str]"]:
    """numeric meeting_id → (native_id, platform), via the store (it owns the meetings table). Best-effort."""
    fn = getattr(store, "native_for", None)
    if fn is None:
        return None
    try:
        return await fn(meeting_id)
    except Exception:  # noqa: BLE001 — resolution is best-effort; a miss leaves the feed unwritten
        return None


# ── who wrote an entry ──────────────────────────────────────────────────────────────────────────
#
# Every bot appends to the one ``transcription_segments`` stream, so the stream itself cannot say
# which meeting an entry may speak for. Each entry therefore carries, beside its ``payload``:
#
#   * ``auth`` — the ``header.payload`` part of the bot's session MeetingToken (its claims, which
#     name the meeting); and
#   * ``sig``  — HMAC-SHA256 of the ``payload`` string, keyed with the whole token, hex.
#
# The collector rebuilds the token from ``auth`` with the secret that minted it (``MEETING_TOKEN_SECRET``),
# so the bearer itself never enters Redis, then admits the entry only when the signature holds, the
# token is valid, and the payload's ``meeting_id`` is the token's. Anything else is acknowledged and
# dropped. The check sits on the stream-facing paths (``consume_segments``, ``reclaim_segments``);
# ``ingest`` stays the pure per-message step.


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


# The signer is transcript.v1's (``segment_entry.py``, vendored byte for byte): the bot's sink
# (``transcript-redis.ts`` ``entryAuth``) in Python, for the tools that publish to the stream the way a
# bot does. Re-exported here, where those tools import it from.
signed_entry = segment_entry.signed_entry


#: The one encoded form a ``sig`` has: an HMAC-SHA256 hexdigest, lowercase, as both signers write it
#: (``signed_entry`` here, ``createHmac(...).digest('hex')`` in the bot's sink).
_SIG_FORM = re.compile(r"[0-9a-f]{64}")


def _admitted(fields: dict) -> bool:
    """Whether a stream entry was written by a session whose MeetingToken names the meeting the
    entry speaks for. Never raises: an entry that cannot be parsed or verified is refused, and the
    callers acknowledge a refused entry like any other — a malformed one must not abort the batch
    and come back on every reclaim."""
    try:
        return _verify_entry(fields)
    except Exception:  # noqa: BLE001 — any fault reading an entry is a refusal, never a stalled batch
        return False


def _verify_entry(fields: dict) -> bool:
    from vexa_meeting_api.doors.inbound.meeting_token import sign, verify_meeting_token

    auth, sig, payload = fields.get("auth"), fields.get("sig"), fields.get("payload")
    secret = os.environ.get("MEETING_TOKEN_SECRET")
    if not (isinstance(auth, str) and isinstance(sig, str) and isinstance(payload, str) and secret):
        return False
    if not _SIG_FORM.fullmatch(sig):
        return False
    if auth.count(".") != 1:
        return False
    # The entry carries the token's header.payload only; its signature is recomputed under the
    # MeetingToken key (derived from MEETING_TOKEN_SECRET, meeting_token.sign), never that secret itself.
    token = f"{auth}.{_b64url(sign(auth.encode('ascii', 'replace'), secret))}"
    try:
        claims = verify_meeting_token(token, secret=secret)
        data = json.loads(payload)
        meeting_id = int(data.get("meeting_id"))
        token_meeting = int(claims.get("meeting_id"))
    except (ValueError, TypeError, AttributeError):
        return False
    expected = segment_entry.signature(token, payload)
    # Both sides are ASCII hex by now; compared as bytes, as compare_digest requires for anything else.
    signed = hmac.compare_digest(expected.encode("ascii"), sig.encode("ascii"))
    return signed and meeting_id == token_meeting


def _log_refused(message_id: str) -> None:
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event("segment_entry_refused", audience="system", level="warning",
                  span="collector.ingest", fields={"message_id": message_id})
    except Exception:  # noqa: BLE001
        pass


def _log_publish_failure(meeting_id: int, e: Exception) -> None:
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event("segment_publish_failed", audience="system", level="warning",
                  span="collector.ingest", fields={"meeting_id": meeting_id, "error": str(e)})
    except Exception:  # noqa: BLE001
        pass


async def _erased(store: TranscriptStore, meeting_id: int) -> bool:
    """Whether ``meeting_id``'s transcript was deleted by its owner, so nothing for it is ingested.

    A lookup that fails answers "not erased": refusing would drop the segment for good (the batch is
    acked either way), and every transcript reader checks the deletion stamp itself, so what an
    outage can cost here is retention of a late segment, never its exposure."""
    try:
        return bool(await store.transcript_erased(meeting_id))
    except Exception as e:  # noqa: BLE001 — never abort the batch on the check
        try:
            from vexa_meeting_api.machinery.infra.logs import log_event

            log_event("segment_erased_check_failed", audience="system", level="warning",
                      span="collector.ingest", fields={"meeting_id": meeting_id, "error": str(e)})
        except Exception:  # noqa: BLE001
            pass
        return False


# A draft is "covered" by a confirmed row of the same track whose window contains it (one
# confirmed segment can replace several drafts); 1 ms slack, in the segments' seconds.
_COVER_EPS = 1e-3


def _is_csrc(row: dict) -> bool:
    """Teams CSRC rows (the discriminator ``db_writer.threshold_for`` uses): Teams sends its own snapshot."""
    return row.get("source") == "merged" and str(row.get("speaker_key") or "").startswith("csrc:")


def _is_open_draft(row: dict) -> bool:
    return (not row.get("completed")) and bool((row.get("text") or "").strip()) and row.get("source") != "chat"


def _same_track(a: dict, b: dict) -> bool:
    if a.get("speaker_key") and b.get("speaker_key"):
        return a["speaker_key"] == b["speaker_key"]
    return (a.get("speaker") or "") == (b.get("speaker") or "")


def _covered(d: dict, confirmed: list) -> bool:
    try:
        ds, de = float(d["start"]), float(d["end"])
    except (KeyError, TypeError, ValueError):
        return False
    if de - ds <= _COVER_EPS:  # the in-progress (zero-length) window is never covered
        return False
    for c in confirmed:
        try:
            cs, ce = float(c["start"]), float(c["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if _same_track(c, d) and cs - _COVER_EPS <= ds and de <= ce + _COVER_EPS:
            return True
    return False


def open_drafts(rows: dict, speaker: str) -> list:
    """``speaker``'s COMPLETE open-draft set in the live tail, in start order: non-empty, non-chat
    drafts of that slot (``""`` for unnamed) that no confirmed row of the same track covers."""
    confirmed = [r for r in rows.values() if r.get("completed")]
    out = [
        r for r in rows.values()
        if (r.get("speaker") or "") == speaker and _is_open_draft(r) and not _covered(r, confirmed)
    ]
    return sorted(out, key=lambda r: float(r.get("start") or 0.0))


def _full_drafts() -> bool:
    """``VEXA_LIVE_FULL_DRAFTS``: does a live bundle's ``pending`` carry the speaker's every open draft?"""
    return env_flag("VEXA_LIVE_FULL_DRAFTS", default=False)


async def _live_rows(store: TranscriptStore, meeting_id: int) -> Optional[dict]:
    """The live tail, or ``None`` when the store has no reader the read fails, or
    ``VEXA_LIVE_FULL_DRAFTS`` is off (→ the entry-only bundle)."""
    fn = getattr(store, "live_rows", None)
    if fn is None or not _full_drafts():
        return None
    try:
        rows = await fn(meeting_id)
    except Exception as e:  # noqa: BLE001 — the fallback is the entry-only bundle
        _log_publish_failure(meeting_id, e)
        return None
    return rows if isinstance(rows, dict) else None


async def ingest(store: TranscriptStore, redis: RedisBus, message: dict, *,
                 act_results: Optional[ActResults] = None) -> int:
    """Process ONE ``transcription_segments`` stream message.

    ``message`` is the decoded stream fields (``{"payload": "<json>"}``). Parses the payload,
    appends each valid segment to ``store``, then publishes one ``:mutable`` update per meeting
    so the gateway ``/ws`` fan-in forwards it live. Returns the count of persisted segments.

    ``meeting_id`` comes from the payload; the stream-facing callers admit an entry only when its
    session's MeetingToken names that meeting (``_admitted``).

    ``act_results`` keeps what the bot answered to a command it cannot carry out; without it such an
    answer is ignored.
    """
    payload_raw = message.get("payload")
    if not payload_raw:
        return 0
    try:
        data = json.loads(payload_raw) if isinstance(payload_raw, (str, bytes)) else payload_raw
    except (json.JSONDecodeError, ValueError):
        return 0

    msg_type = data.get("type", "transcription")
    if msg_type == "session_end":
        # P23/P0: the collector owns tc:meeting:{meeting_id} (the numeric ROW id, cross-tenant safe) —
        # emit the session_end marker the copilot worker + terminal SSE read off it (the agent relay used
        # to do this; the agent now only consumes). Key the marker by the numeric row id (never the
        # native id, which collides across users/rows). The marker's ``session_uid`` stays the native/session
        # id for display — the field name transcript.v1's SessionEnd seals, the same one a segment carries. When no numeric id is present (an older bot that only sent a native/uid) there is no
        # row to key on → skip; the copilot reaps on idle anyway.
        mid_raw = data.get("meeting_id")
        try:
            meeting_id = int(mid_raw) if mid_raw is not None else None
        except (TypeError, ValueError):
            meeting_id = None
        if meeting_id is not None and not await _erased(store, meeting_id):
            uid = data.get("native_meeting_id") or data.get("uid") or data.get("session_uid") or str(meeting_id)
            try:
                await redis.xadd(_transcript_stream(meeting_id), {"type": "session_end", "session_uid": uid})
            except Exception as e:  # noqa: BLE001 — best-effort; never abort the batch
                _log_publish_failure(meeting_id, e)
        return 0
    if msg_type == "transcript_retract":
        # The bot withdraws superseded/over-extended pending drafts (the mixed lane's full-replace tail).
        # Delete them from the durable store AND append a `retract` marker to the row-scoped stream so the
        # copilot worker + terminal SSE drop them live (mirrors the session_end marker path above).
        mid_raw = data.get("meeting_id")
        try:
            meeting_id = int(mid_raw) if mid_raw is not None else None
        except (TypeError, ValueError):
            meeting_id = None
        seg_ids = data.get("segment_ids")
        if meeting_id is None or not isinstance(seg_ids, list) or not seg_ids:
            return 0
        if await _erased(store, meeting_id):
            return 0
        ids = [str(s) for s in seg_ids if s]
        # The speakers whose open draft this withdraws: each gets its updated set afterwards.
        before = await _live_rows(store, meeting_id) or {}
        withdrawn = [before[sid] for sid in ids if sid in before]
        affected = list(dict.fromkeys(
            r.get("speaker") or "" for r in withdrawn if _is_open_draft(r) and not _is_csrc(r)))
        try:
            await store.delete_segments(meeting_id, ids)
        except Exception as e:  # noqa: BLE001 — best-effort; never abort the batch on a retract
            _log_publish_failure(meeting_id, e)
        try:
            await redis.xadd(_transcript_stream(meeting_id), {"type": "retract", "segment_ids": ids})
            await redis.publish(
                _mutable_channel(meeting_id),
                json.dumps({"type": "transcript_retract", "meeting": {"id": meeting_id}, "segment_ids": ids}),
            )
            remaining = {k: v for k, v in before.items() if k not in set(ids)}
            for spk in affected:
                await redis.publish(
                    _mutable_channel(meeting_id),
                    json.dumps({"type": "transcript", "meeting": {"id": meeting_id}, "speaker": spk,
                                "confirmed": [], "pending": open_drafts(remaining, spk), "ts": _now_iso()}),
                )
        except Exception as e:  # noqa: BLE001 — best-effort live fan-out
            _log_publish_failure(meeting_id, e)
        return 0
    if msg_type == "transcription_progress":
        # How far transcription is behind capture (backlog_s), how long the speaker has been quiet
        # (silence_s), and whether the bot is finishing its final pass. Nothing is persisted: it rides
        # the row-scoped feed so the terminal can say "catching up" instead of "no words".
        try:
            meeting_id = int(data.get("meeting_id"))
        except (TypeError, ValueError):
            return 0
        if await _erased(store, meeting_id):
            return 0

        def _num(v):
            return round(float(v), 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        try:
            await redis.xadd(_transcript_stream(meeting_id), {
                "type": "progress", "backlog_s": _num(data.get("backlog_s")),
                "silence_s": _num(data.get("silence_s")), "finishing": bool(data.get("finishing")),
            })
        except Exception as e:  # noqa: BLE001 — best-effort, like every live marker
            _log_publish_failure(meeting_id, e)
        return 0
    if msg_type == "chat_send_result":
        # The bot's outcome for one chat send (`chat_delivery.py`): it settles only a send that is
        # still `queued` and was sent into the meeting this entry's token names. Nothing is persisted
        # beyond that record, nothing is fanned out, and a fault never aborts the batch.
        try:
            meeting_id = int(data.get("meeting_id"))
        except (TypeError, ValueError):
            return 0
        request_id, posted = data.get("id"), data.get("posted")
        if not isinstance(request_id, str) or not isinstance(posted, bool):
            return 0
        reason = data.get("reason")
        try:
            await redis.settle_chat_send(
                request_id, meeting_id=meeting_id, posted=posted,
                reason=reason if isinstance(reason, str) else None,
            )
        except Exception as e:  # noqa: BLE001 — best-effort, like every typed bus message
            _log_publish_failure(meeting_id, e)
        return 0
    if msg_type == "act_result":
        # The bot could not carry out a command. Kept for whoever sent it; not a word anyone said, so
        # it is neither stored nor published with the transcript. A fault never aborts the batch.
        try:
            meeting_id = int(data.get("meeting_id"))
        except (TypeError, ValueError):
            return 0
        if act_results is not None:
            try:
                await act_results.keep(meeting_id, str(data.get("action") or ""),
                                       str(data.get("outcome") or ""))
            except Exception as e:  # noqa: BLE001 — best-effort, like every typed bus message
                _log_publish_failure(meeting_id, e)
        return 0
    if msg_type not in ("transcription", "transcript"):
        # session_start / speaker events are out of scope for this segment unit.
        return 0

    try:
        meeting_id = int(data.get("meeting_id"))
    except (TypeError, ValueError):
        return 0

    raw_segments = data.get("segments")
    if not isinstance(raw_segments, list):
        return 0
    # A meeting whose owner deleted its transcript takes nothing more: no live hash, no
    # active_meetings entry, no tc:meeting feed, no mutable publish.
    if await _erased(store, meeting_id):
        return 0

    persisted: list[dict] = []
    for raw in raw_segments:
        seg = _coerce_segment(raw)
        if seg is None:
            continue
        await store.append_segment(meeting_id, seg)
        persisted.append(seg)

    if persisted:
        # Publish a change-only mutable update (bot's live-path shape). ``confirmed`` carries the
        # completed segments, ``pending`` the drafts — the dashboard renders both.
        confirmed = [s for s in persisted if s["completed"]]
        pending = [s for s in persisted if not s["completed"]]
        speaker = persisted[0].get("speaker") or ""
        # With VEXA_LIVE_FULL_DRAFTS, ``pending`` is the speaker's complete open-draft set (a client
        # replaces that speaker's drafts with it) plus this entry's drafts of other speakers. Teams
        # CSRC entries keep the entry-only bundle: that lane sends its own snapshot.
        live = None if any(_is_csrc(s) for s in persisted) else await _live_rows(store, meeting_id)
        if live is not None:
            rows = {**live, **{s["segment_id"]: s for s in persisted}}
            pending = open_drafts(rows, speaker) + [
                s for s in pending if (s.get("speaker") or "") != speaker and (s.get("text") or "").strip()]
        # Stamp the NATIVE meeting id (and platform) so the agent-api live relay can re-key
        # numeric→native WITHOUT a user-scoped /meetings lookup (which fails for any meeting not owned
        # by the relay's bot key → segments never reach the terminal's native channel). The collector
        # owns the mapping (it persists by meeting_id); best-effort — a miss leaves it numeric-only.
        # PREFER the native id the producer STAMPED on the segment (P23: one writer, no re-derivation —
        # and no DB lookup that can miss, which left tc:meeting:{native} empty and the copilot starved).
        # Fall back to the store mapping only for older bots that don't stamp it.
        # The bot stamps the native id but not the platform, so the platform comes from the store's
        # (cached, immutable-per-row) mapping whenever the producer did not stamp it.
        native_id = data.get("native_meeting_id")
        platform_native = data.get("platform")
        if not native_id or not platform_native:
            pair = await _resolve_native(store, meeting_id)
            if pair:
                native_id = native_id or pair[0]
                platform_native = platform_native or pair[1]
        # FAULT-ISOLATED (P18): the segments are already persisted (durable). A transient redis blip on
        # the live publish must NOT propagate out of ingest() — that would abort the batch BEFORE
        # consume_segments acks it. Surface it and return the persisted count.
        try:
            await redis.publish(
                _mutable_channel(meeting_id),
                json.dumps({
                    "type": "transcript",
                    "meeting": {"id": meeting_id, "native_id": native_id, "platform": platform_native},
                    "speaker": speaker,
                    "confirmed": confirmed,
                    "pending": pending,
                    "ts": _now_iso(),
                }),
            )
        except Exception as e:  # noqa: BLE001 — publish is best-effort; persistence already succeeded
            _log_publish_failure(meeting_id, e)
        # Each captured chat line also goes out as a ws.v1 `chat_message` frame on
        # va:meeting:{id}:chat — the channel the gateway /ws subscribes per meeting. The collector is
        # its one producer, for the same reason it is the transcript feed's: it is where a chat
        # segment is first known to be durable. Best-effort, like the publish above.
        for seg in persisted:
            if not is_chat(seg):
                continue
            try:
                await redis.publish(
                    chat_channel(meeting_id),
                    json.dumps(chat_frame(seg, meeting_id=meeting_id, native_id=native_id,
                                          platform=platform_native)),
                )
            except Exception as e:  # noqa: BLE001 — persistence already succeeded
                _log_publish_failure(meeting_id, e)
        # P23/P0: the collector is the SINGLE writer of the transcript feed tc:meeting:{meeting_id}
        # (the numeric ROW id — cross-tenant safe; the native id collided across users/rows). Append each
        # persisted segment (confirmed + pending, in order) for the copilot worker + terminal SSE. Written
        # unconditionally now (no longer gated on native resolution — the row id is always in scope). The
        # native id still rides in the wire payload for DISPLAY. Empty-text segments are skipped.
        stream = _transcript_stream(meeting_id)
        wire_uid = native_id or str(meeting_id)
        for seg in persisted:
            if not (seg.get("text") or "").strip():
                continue
            try:
                await redis.xadd(stream, _to_native_wire(wire_uid, seg))
            except Exception as e:  # noqa: BLE001 — best-effort; persistence already succeeded
                _log_publish_failure(meeting_id, e)

    return len(persisted)


async def consume_segments(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    act_results: Optional[ActResults] = None,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = CONSUMER_NAME,
    count: int = 10,
) -> int:
    """Drain ONE batch from the bus: read → admit → ingest each → ack. An entry its session did not
    sign for its own meeting is acknowledged and dropped. Returns the total segments persisted
    across the batch. No background loop — the caller drives it (eval ``tick``)."""
    batch = await redis.read_segments(group=group, consumer=consumer, stream=stream, count=count)
    total = 0
    acked: list[str] = []
    for message_id, fields in batch:
        if _admitted(fields):
            total += await ingest(store, redis, fields, act_results=act_results)
        else:
            _log_refused(message_id)
        acked.append(message_id)
    if acked:
        await redis.ack(group=group, stream=stream, message_ids=acked)
    return total


async def reclaim_segments(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    act_results: Optional[ActResults] = None,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = CONSUMER_NAME,
    min_idle_ms: int = RECLAIM_MIN_IDLE_MS,
    ttl_ms: int = CONSUMER_TTL_MS,
    count: int = 10,
) -> int:
    """#636: reclaim ORPHANED entries — a crashed replica's delivered-but-un-acked batch that sits
    in its PEL with no surviving owner — and drain them through the SAME ``ingest`` → ``ack`` path
    ``consume_segments`` uses, so at-least-once delivery holds across replicas.

    One bounded ``XAUTOCLAIM`` per call (``min_idle_ms`` gated). The gate is load-bearing: an entry
    that a LIVE peer merely holds in-flight (pending for the sub-second between its XREADGROUP and
    XACK) idles far less than ``min_idle_ms`` and is therefore NEVER stolen — only a genuinely
    orphaned batch (idle past the threshold) is reclaimed. A single call with a bounded ``count`` is
    sufficient: XAUTOCLAIM returns a continuation cursor and the NEXT tick continues from it, so this
    never loops-to-exhaustion inside one tick (which would reintroduce a hang surface). Returns the
    total segments persisted from the reclaimed batch."""
    reclaimed = await redis.reclaim_orphans(
        group=group, stream=stream, consumer=consumer, min_idle_ms=min_idle_ms, count=count
    )
    total = 0
    acked: list[str] = []
    for message_id, fields in reclaimed:
        if _admitted(fields):
            total += await ingest(store, redis, fields, act_results=act_results)
        else:
            _log_refused(message_id)
        acked.append(message_id)
    if acked:
        await redis.ack(group=group, stream=stream, message_ids=acked)
    # #660: same sweep, second sub-step — prune abandoned per-recreate ghost consumers so the group
    # tracks only live replicas. Kept AFTER the reclaim so we never delete a consumer whose orphaned
    # batch we might still be draining this tick.
    await prune_idle_consumers(
        redis, stream=stream, group=group, consumer=consumer, ttl_ms=ttl_ms
    )
    return total


async def prune_idle_consumers(
    redis: RedisBus,
    *,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = CONSUMER_NAME,
    ttl_ms: int = CONSUMER_TTL_MS,
) -> int:
    """#660: remove ABANDONED consumers from ``group``. A container recreate (compose
    ``--force-recreate``, a k8s pod restart, a rolling deploy) mints a NEW ``collector-<hostname>``
    and orphans the OLD name in the group forever: it read its last message, will never read
    another, and no other path removes it. Left unchecked the group fills with dead names that
    inflate operator ``XINFO`` reads and muddy ``/health``.

    Enumerate ``XINFO CONSUMERS group`` and ``XGROUP DELCONSUMER`` any consumer that is BOTH:

      * ``pending == 0`` — holds no delivered-but-un-acked batch. This is load-bearing: a consumer
        with an in-flight batch is NEVER pruned (deleting it would abandon a real batch — that is
        what the #636 orphan-reclaim exists to recover, and pruning must not manufacture orphans).
      * ``idle > ttl_ms`` — quiet far longer than any live replica, which re-registers on its next
        ``XREADGROUP``. The high floor (default 30 min ≫ RECLAIM_MIN_IDLE_MS) keeps a briefly-quiet
        live replica safe.

    Never prunes ``consumer`` (self): the running replica is live by definition and re-registers
    every tick. Idempotent and self-healing. On a Redis without ``XINFO CONSUMERS`` / ``XGROUP
    DELCONSUMER`` (or an older server that rejects them) ``list_consumers`` degrades to ``[]`` — the
    same no-op-on-unsupported contract ``reclaim_orphans`` uses — so this becomes a no-op and the
    consume path is untouched. Returns the number of consumers pruned."""
    consumers = await redis.list_consumers(group=group, stream=stream)
    pruned = 0
    for info in consumers:
        name = info.get("name")
        if not name or name == consumer:
            continue
        if int(info.get("pending") or 0) != 0:
            continue
        if int(info.get("idle") or 0) <= ttl_ms:
            continue
        # DELCONSUMER returns the pending count it held (0 for a ghost we just gated on) — the delete
        # happens regardless of that number, so count the prune here, not on the (falsy) return.
        await redis.delete_consumer(group=group, stream=stream, consumer=name)
        pruned += 1
    return pruned
