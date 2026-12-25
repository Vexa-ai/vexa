"""Voices in a recording from one microphone: its lines labelled «Voice 1», «Voice 2» after it ends. Beta.

Only a voice note (one microphone) whose owner switched ``in_person`` on with the confirmation text ``IN_PERSON``
(identity's person setting; the confirmation says the people in the room are told and agree, and that it is not
for rooms in Illinois, Texas or Colorado), and only where the ``room_voices`` feature is named. The separator (the
transcription service's ``/v1/audio/voices``) answers when each voice speaks; this module decides each line's
voice from that and writes the speaker of the lines, never their words or times. Nothing that describes a voice
reaches this service: only times and voice numbers, valid within the one recording. The record is
``outputs/transcripts/voices_record.py``.

- A line goes to the voice heard longest in it; one in which two voices talk at the same time for at least
  ``BOTH_SHARE`` of it is shown under both («Voice 1 and Voice 2»); a line in which no voice is heard enough keeps its speaker.
- One «no» (``refuse_voices``) puts back the speakers the lines had at once, and no labels are made for that
  meeting again. A run still working when the «no» comes cannot write (``transcription_run.holds``).
- A recording that is deleted, was not kept, or ended more than ``KEPT_FOR`` (24 hours) ago gives no labels.
- When the separator fails, the lines stay as they are, ``voices.state`` is ``failed`` and the answer says so.
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol

import httpx

from vexa_meeting_api.outputs.transcribe.service import TOTAL_SEC, TranscribeFault, _held
from vexa_meeting_api.outputs.transcripts import voices_record
from vexa_meeting_api.outputs.transcripts.segment_time import EPOCH_THRESHOLD_S

logger = logging.getLogger(__name__)

FEATURE = "room_voices"
#: The person setting, and the value that names the confirmation text they agreed to.
SETTING = "in_person"
IN_PERSON = "in-person.v1"
PLATFORM = "voice_note"
#: Two voices talking at the same time for this share of a line make it a line of both.
BOTH_SHARE = 0.3
#: A voice heard for less of a line than this does not name it.
LEAST_SHARE = 0.2
#: A name a person gives, after trimming.
LONGEST_NAME = 64
#: How long after a note ends its voices may still be told apart.
KEPT_FOR = timedelta(hours=24)


class Separator(Protocol):
    """A recording in, ``[{start, end, voice}]`` out, in seconds from the recording's start."""

    async def pieces(self, master: bytes) -> list: ...


#: Whether this person's ``in_person`` setting names ``IN_PERSON`` now.
Switch = Callable[[int], Awaitable[bool]]


def voice_of(start: float, end: float, spans: "list[tuple[float, float, int]]") -> Optional[str]:
    """The voice of a line from ``start`` to ``end``: the one heard longest in it; "1+2" when two voices talk at the
    same time for at least ``BOTH_SHARE`` of the line; None when no voice is heard for ``LEAST_SHARE`` of it. Turns
    taken one after the other inside a line are not two at once: the line goes to the voice heard longest."""
    length = end - start
    if length <= 0:
        return None
    heard: "dict[int, float]" = defaultdict(float)
    edges: "list[tuple[float, int, int]]" = []
    for s, e, voice in spans:
        if s >= end:
            break
        s, e = max(s, start), min(e, end)
        if e > s:
            heard[voice] += e - s
            edges += [(s, 1, voice), (e, -1, voice)]
    ranked = sorted(heard.items(), key=lambda pair: -pair[1])
    if not ranked or ranked[0][1] / length < LEAST_SHARE:
        return None
    together: "dict[int, float]" = defaultdict(float)
    talking: "dict[int, int]" = defaultdict(int)
    last = start
    for at, step, voice in sorted(edges):
        now = [v for v, n in talking.items() if n > 0]
        if len(now) > 1:
            for v in now:
                together[v] += at - last
        last = at
        talking[voice] += step
    pair = sorted(together.items(), key=lambda p: -p[1])[:2]
    if len(pair) == 2 and pair[1][1] / length >= BOTH_SHARE:
        return voices_record.BOTH.join(str(v) for v in sorted(v for v, _ in pair))
    return str(ranked[0][0])


def on_one_clock(rows: list, started_at: Optional[float], recordings: list) -> "tuple[list, list]":
    """Lines and voice pieces in the same seconds. ``recordings`` is ``[(offset, clock, pieces)]`` as the
    recordings seam gives them. With a clock both are epoch seconds; without one, seconds from the start."""
    clock = next((c for _, c, _ in recordings if c is not None), None)
    spans = []
    for offset, _, found in recordings:
        zero = (clock or 0.0) + offset
        spans += [(zero + float(p["start"]), zero + float(p["end"]), int(p["voice"])) for p in found]
    lines = []
    for row in rows:
        start, end = float(row["start"]), float(row["end"])
        if clock is not None and start < EPOCH_THRESHOLD_S:
            if started_at is None:
                continue
            start, end = start + started_at, end + started_at
        elif clock is None and start >= EPOCH_THRESHOLD_S:
            if started_at is None:
                continue
            start, end = start - started_at, end - started_at
        lines.append((row, start, end))
    return lines, sorted(spans)


async def _one_microphone(store: Any, user_id: int, meeting_id: int) -> dict:
    rows = await store.list_meetings(user_id, meeting_id=meeting_id, slim=True)
    row = rows[0] if rows else None
    if row is None or row.get("shared"):
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    if row.get("platform") != PLATFORM:
        raise TranscribeFault("not_one_microphone", "voices are told apart only in a recording from one microphone")
    return row


def _still_kept(row: dict, now: datetime) -> bool:
    """Whether the note ended within ``KEPT_FOR`` of ``now``: labels are made only while its sound is fresh, the same
    span wherever in the day the note ended."""
    ended = row.get("end_time") or row.get("start_time")
    if not ended:
        return True
    at = ended if isinstance(ended, datetime) else datetime.fromisoformat(str(ended).replace("Z", "+00:00"))
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return now - at <= KEPT_FOR


def _on_when_recorded(row: dict) -> bool:
    """Whether the owner's setting named ``IN_PERSON`` when the note started (kept on the note by its start)."""
    return ((row.get("data") or {}).get(PLATFORM) or {}).get(SETTING) == IN_PERSON


async def make_labels(*, store: Any, separator: Separator, every_master: Callable, switch: Switch, user_id: int,
                      meeting_id: int, now: Optional[datetime] = None) -> dict:
    """Label the lines of a finished voice note by voice. ``{"meeting_id", "voices", "lines_labelled",
    "two_at_once", "beta": true}``, or a ``TranscribeFault``: ``switch_off`` (the owner's setting does not name
    ``IN_PERSON``), ``off_when_recorded`` (it did not when the note started), ``withdrawn`` (someone said no),
    ``not_kept`` (no recording to read, or the note ended more than ``KEPT_FOR`` ago),
    ``voices_failed`` (the separator failed; the lines are unchanged), ``not_one_microphone``, and the refusals of
    a run of the meeting."""
    now = now or datetime.now(timezone.utc)
    row = await _one_microphone(store, user_id, meeting_id)
    if not await switch(user_id):
        raise TranscribeFault("switch_off", "the owner has not switched recording in a room on")
    if not _on_when_recorded(row):
        raise TranscribeFault("off_when_recorded", "recording in a room was not switched on when this note started")
    if not _still_kept(row, now):
        raise TranscribeFault("not_kept", "voices are told apart only within a day of the recording")
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        kept = await store.speech_rows(meeting_id)
        if kept["voices"].get("state") == "withdrawn":
            raise TranscribeFault("withdrawn", "someone in the room said no; this meeting gets no voices")
        if not kept["rows"]:
            raise TranscribeFault("no_segments", f"meeting {meeting_id} has no lines to label")
        earlier = kept["voices"].get("state")
        if not await store.note_voices(meeting_id, "working"):
            raise TranscribeFault("withdrawn", "someone in the room said no; this meeting gets no voices")
        try:
            counted, labels = await _label(store, separator, every_master, meeting_id, run_id, kept)
        except BaseException:
            # Whatever stopped this run, the labels an earlier one made still stand; a «no» is never overwritten.
            await store.note_voices(meeting_id, "done" if earlier == "done" else "failed")
            raise
    return {"meeting_id": meeting_id, "voices": counted, "lines_labelled": len(labels),
            "two_at_once": sum(1 for v in labels.values() if voices_record.BOTH in v), "beta": True}


async def _label(store: Any, separator: Separator, every_master: Callable, meeting_id: int, run_id: str,
                 kept: dict) -> tuple:
    """Tell the voices apart and write the labels; ``(voices, labels)``."""
    recordings = await _pieces(separator, every_master, meeting_id)
    lines, spans = on_one_clock(kept["rows"], kept["started_at"], recordings)
    old = kept["voices_lines"]
    before = dict(old.get("before") or {})
    names = dict(kept["voices"].get("names") or {})
    labels: "dict[str, str]" = {}
    by_id = {r["segment_id"]: dict(r) for r in kept["rows"]}
    for line, start, end in lines:
        voice = voice_of(start, end, spans)
        if voice is None:
            continue
        sid = line["segment_id"]
        before.setdefault(sid, line.get("speaker"))
        by_id[sid]["speaker"] = voices_record.speaker_for(voice, names)
        labels[sid] = voice
    for sid, speaker in before.items():
        if sid not in labels and sid in by_id:
            by_id[sid]["speaker"] = speaker
    counted = len({v for *_, v in spans})
    refused = await store.replace_transcript(
        meeting_id, run_id, list(by_id.values()), replaced=kept["rows"],
        outcome={voices_record.SHOWN: {"state": "done", "names": names, "voices": counted},
                 voices_record.LINES: {"labels": labels, "before": before}})
    if refused == "withdrawn":
        raise TranscribeFault("withdrawn", "someone in the room said no meanwhile; nothing was written")
    if refused:
        raise TranscribeFault(refused, f"meeting {meeting_id} was deleted or changed meanwhile")
    return counted, labels


async def _pieces(separator: Separator, every_master: Callable, meeting_id: int) -> list:
    recordings = []
    try:
        async with asyncio.timeout(TOTAL_SEC):
            async for offset, clock, master in every_master(meeting_id):
                recordings.append((offset, clock, await separator.pieces(master)))
    except TranscribeFault as fault:
        if fault.kind == "no_recording":
            raise TranscribeFault("not_kept", "the recording is deleted or was not kept; no voices are made "
                                              "without it") from None
        raise
    except TimeoutError:
        raise TranscribeFault("voices_failed", "the voices were not told apart in time; the lines are "
                                               "unchanged") from None
    except Exception as e:  # noqa: BLE001 — any failure leaves the lines as they are, typed
        raise TranscribeFault("voices_failed", f"the separator failed ({type(e).__name__}); the lines are "
                                               "unchanged") from None
    return recordings


async def rename_voice(*, store: Any, user_id: int, meeting_id: int, voice: str, name: Optional[str]) -> dict:
    """Give «Voice N» a name a person chose, for this meeting only; ``name`` None or blank puts «Voice N» back.
    ``{"voices": ...}`` as readers see it."""
    if not (voice.isdigit() and 1 <= int(voice) <= 64):
        raise TranscribeFault("not_found", f"there is no voice {voice}")
    name = (name or "").strip() or None
    if name is not None and (len(name) > LONGEST_NAME or any(ord(c) < 32 for c in name)):
        raise TranscribeFault("bad_name", f"a name is 1 to {LONGEST_NAME} characters on one line")
    await _one_microphone(store, user_id, meeting_id)
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        kept = await store.speech_rows(meeting_id)
        shown = dict(kept["voices"])
        if shown.get("state") != "done":
            raise TranscribeFault("not_done", f"meeting {meeting_id} has no voices told apart")
        names = {k: v for k, v in (shown.get("names") or {}).items() if k != voice}
        if name is not None:
            names[voice] = name
        labels = kept["voices_lines"].get("labels") or {}
        rows = []
        for row in kept["rows"]:
            row = dict(row)
            given = labels.get(row["segment_id"])
            if given is not None and voice in given.split(voices_record.BOTH):
                row["speaker"] = voices_record.speaker_for(given, names)
            rows.append(row)
        shown["names"] = names
        refused = await store.replace_transcript(meeting_id, run_id, rows, replaced=kept["rows"],
                                                 outcome={voices_record.SHOWN: shown})
        if refused:
            raise TranscribeFault(refused, f"meeting {meeting_id} was deleted, changed, or someone said no meanwhile")
    return {"voices": shown}


async def refuse_voices(*, store: Any, user_id: int, meeting_id: int) -> dict:
    """Someone in the room said no: the labels already made are removed at once and none are made again. Taken at
    any time, also while the note is live or before voices were asked for."""
    done = await store.refuse_voices(user_id, meeting_id)
    if done is None:
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    return {"voices": done["voices"], "lines_restored": done["lines_restored"]}


#: A note's live lines are stored a little after it ends, and its recording is put together on read.
AFTER_END_TRIES = 10
AFTER_END_PAUSE_SEC = 30.0


async def after_note_ends(*, store: Any, separator_for: Callable, every_master: Callable, switch: Switch,
                          user_id: int, meeting_id: int, sleep: Callable = asyncio.sleep) -> Optional[dict]:
    """The labels of a note that just ended, where its owner switched it on: asked again while its lines are still
    being stored. None when nothing was made; the reason goes to the log by its kind only."""
    for attempt in range(AFTER_END_TRIES):
        try:
            return await make_labels(store=store, separator=await separator_for(user_id),
                                     every_master=every_master, switch=switch, user_id=user_id,
                                     meeting_id=meeting_id)
        except TranscribeFault as fault:
            if fault.kind in ("not_completed", "already_running") and attempt + 1 < AFTER_END_TRIES:
                await sleep(AFTER_END_PAUSE_SEC)
                continue
            logger.info("voices not made for meeting %s: %s", meeting_id, fault.kind)
            return None
    return None


class HttpSeparator:
    """The ``Separator`` over the deployment's transcription service, ``/v1/audio/voices``."""

    PATH = "/v1/audio/voices"

    def __init__(self, base_url: Optional[str], *, token: Optional[str] = None,
                 transport: Optional[httpx.AsyncBaseTransport] = None, decode: Optional[Callable] = None):
        self.base_url = base_url
        self.token = token
        self._transport = transport
        self._decode = decode

    def _endpoint(self) -> str:
        base = (self.base_url or "").strip().rstrip("/")
        for tail in ("/v1/audio/transcriptions", "/v1/audio/voices"):
            if base.endswith(tail):
                base = base[: -len(tail)]
        return base + self.PATH

    async def pieces(self, master: bytes) -> list:
        from vexa_meeting_api.outputs.transcribe.adapters import decode_master
        from vexa_meeting_api.outputs.upload import audio as upload_audio

        if not self.base_url:
            raise TranscribeFault("voices_failed", "no transcription service is configured; the lines are unchanged")
        decode: Callable[[bytes, Path], Awaitable[None]] = self._decode or decode_master
        with tempfile.TemporaryDirectory() as folder:
            pcm = Path(folder, "master.pcm")
            await decode(master, pcm)
            wav = upload_audio.as_wav(pcm.read_bytes())
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            async with httpx.AsyncClient(transport=self._transport) as client:
                resp = await client.post(self._endpoint(), headers=headers,
                                         files={"file": ("master.wav", wav, "audio/wav")},
                                         timeout=httpx.Timeout(TOTAL_SEC, connect=10.0))
        except httpx.HTTPError as e:
            raise TranscribeFault("voices_failed", f"the separator was not reached ({type(e).__name__}); "
                                                   "the lines are unchanged") from None
        if resp.status_code != 200:
            raise TranscribeFault("voices_failed", f"the separator answered {resp.status_code}; the lines are "
                                                   "unchanged", status=resp.status_code)
        try:
            found = resp.json()["pieces"]
            return [{"start": float(p["start"]), "end": float(p["end"]), "voice": int(p["voice"])} for p in found]
        except (ValueError, KeyError, TypeError):
            raise TranscribeFault("voices_failed", "the separator's answer could not be read; the lines are "
                                                   "unchanged") from None


def separator_from_env(env: Optional[Mapping[str, str]] = None) -> HttpSeparator:
    """The separator the operator names in ``VOICES_SERVICE_URL`` (with ``VOICES_SERVICE_TOKEN``), and no other: a
    recording is sent only to the service named for telling voices apart, never to wherever speech goes."""
    env = os.environ if env is None else env
    url = (env.get("VOICES_SERVICE_URL") or "").strip()
    if not url:
        raise TranscribeFault("voices_off", "this deployment names no service that tells voices apart")
    return HttpSeparator(url, token=(env.get("VOICES_SERVICE_TOKEN") or "").strip() or None)


class IdentitySwitch:
    """The owner's ``in_person`` setting, read from identity's ``GET /internal/users/{id}/settings``. Anything but
    an answer naming ``IN_PERSON`` counts as off."""

    def __init__(self, identity_url: str, internal_secret: str, timeout_s: float = 5.0,
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        self._url = identity_url.rstrip("/")
        self._secret = internal_secret
        self._timeout = timeout_s
        self._transport = transport

    async def __call__(self, user_id: int) -> bool:
        if not self._url or not self._secret:
            return False
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                r = await client.get(f"{self._url}/internal/users/{int(user_id)}/settings",
                                     headers={"X-Internal-Secret": self._secret})
            return r.status_code == 200 and isinstance(body := r.json(), dict) and body.get(SETTING) == IN_PERSON
        except Exception:  # noqa: BLE001 — unknown is off
            return False
