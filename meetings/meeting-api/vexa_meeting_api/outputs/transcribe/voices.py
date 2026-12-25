"""Voices in a recording from one microphone: its lines labelled «Voice 1», «Voice 2» after it ends. Beta.

The labels are made only on the owner's request, which carries their confirmation (``CONSENT``) that the people in
the room were told and agreed, and only where the ``room_voices`` feature is switched on by name. The separator
(the transcription service's ``/v1/audio/voices``) answers when each voice speaks; this module decides each line's
voice from that and writes the speaker of the lines, never their words or times. Nothing that describes a voice
reaches this service: only times and voice numbers, valid within the one recording.

- A line in which one voice speaks most is that voice's; one in which two voices each fill at least
  ``BOTH_SHARE`` of it is «Voice 1 and Voice 2», since one line cannot say which of them said a word; a line in
  which no voice is heard keeps its speaker.
- One «no» (``refuse_voices``) puts the speakers the lines had back at once, and no labels are made for that
  meeting again. A run still working when the «no» comes cannot write (``transcription_run.holds``).
- A recording that is deleted, or was not kept, gives no labels: the separator needs its sound.
- When the separator fails, the lines stay as they are and the answer says so (``voices_failed``).
"""
from __future__ import annotations

import asyncio
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Protocol

import httpx

from vexa_meeting_api.outputs.transcribe.service import TOTAL_SEC, TranscribeFault, _held
from vexa_meeting_api.outputs.transcripts.segment_time import EPOCH_THRESHOLD_S

FEATURE = "room_voices"
FIELD = "voices"

#: What the owner confirms. Its id travels with each request and is kept with the labels.
CONSENT = {
    "id": "room-voices-consent-1",
    "text": ("Everyone in the room was told before the recording that Vexa software tells their voices apart, "
             "and agreed. Nobody in the room was in Illinois, Texas or Colorado: Vexa does not offer this for "
             "rooms there."),
    "beta": ("Beta. Lines are labelled Voice 1, Voice 2 after the recording. Words may be missing or under the "
             "wrong voice, most of all when two people talk at once or far from the phone."),
}

#: Each of two voices filling this share of a line makes it a line of both.
BOTH_SHARE = 0.3
#: A voice heard for less of a line than this does not name it.
LEAST_SHARE = 0.2


class Separator(Protocol):
    """A recording in, ``[{start, end, voice}]`` out, in seconds from the recording's start."""

    async def pieces(self, master: bytes) -> list: ...


def label(voice: int) -> str:
    return f"Voice {voice}"


def both(voices: "list[int]") -> str:
    return " and ".join(label(v) for v in sorted(voices))


def voice_of(start: float, end: float, spans: "list[tuple[float, float, int]]") -> Optional[str]:
    """The label of a line from ``start`` to ``end``, or None when no voice is heard enough in it."""
    length = end - start
    if length <= 0:
        return None
    heard: "dict[int, float]" = defaultdict(float)
    for s, e, voice in spans:
        if s >= end:
            break
        overlap = min(e, end) - max(s, start)
        if overlap > 0:
            heard[voice] += overlap
    filled = sorted(((t / length, v) for v, t in heard.items()), reverse=True)
    if not filled or filled[0][0] < LEAST_SHARE:
        return None
    many = [v for share, v in filled if share >= BOTH_SHARE]
    return both(many) if len(many) > 1 else label(filled[0][1])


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


def _record(data_voices: Optional[dict]) -> dict:
    return dict(data_voices or {})


async def make_labels(*, store: Any, separator: Separator, every_master: Callable, user_id: int,
                      meeting_id: int, confirm: Any) -> dict:
    """Label the lines of a finished meeting by voice. ``{"meeting_id", "voices", "lines_labelled",
    "two_at_once"}``, or a ``TranscribeFault``: ``consent_required``, ``refused`` (someone said no),
    ``not_kept`` (no recording to read), ``voices_failed`` (the separator failed; the lines are unchanged),
    and the refusals of a run of the meeting."""
    if confirm != CONSENT["id"]:
        raise TranscribeFault("consent_required", CONSENT["text"])
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        kept = await store.speech_rows(meeting_id)
        if kept.get("voices", {}).get("state") == "refused":
            raise TranscribeFault("refused", "someone in the room said no; this meeting gets no voices")
        if not kept["rows"]:
            raise TranscribeFault("no_segments", f"meeting {meeting_id} has no lines to label")
        recordings = []
        try:
            async with asyncio.timeout(TOTAL_SEC):
                async for offset, clock, master in every_master(meeting_id):
                    recordings.append((offset, clock, await separator.pieces(master)))
        except TranscribeFault as fault:
            if fault.kind == "no_recording":
                raise TranscribeFault("not_kept", "the recording is deleted or was not kept; no voices are "
                                                  "made without it") from None
            raise
        except TimeoutError:
            raise TranscribeFault("voices_failed", "the voices were not told apart in time; the lines are "
                                                   "unchanged") from None
        lines, spans = on_one_clock(kept["rows"], kept["started_at"], recordings)
        record = _record(kept.get("voices"))
        before = dict(record.get("before") or {})
        given: "dict[str, str]" = {}
        rows = []
        for row in kept["rows"]:
            rows.append(dict(row))
        by_id = {r["segment_id"]: r for r in rows}
        for row, start, end in lines:
            name = voice_of(start, end, spans)
            if name is None:
                continue
            sid = row["segment_id"]
            before.setdefault(sid, row.get("speaker"))
            by_id[sid]["speaker"] = name
            given[sid] = name
        record = {"state": "labelled", "consent": CONSENT["id"], "labels": given, "before": before,
                  "voices": len({v for *_, v in spans}),
                  "two_at_once": sum(1 for n in given.values() if " and " in n)}
        refused = await store.replace_transcript(meeting_id, run_id, rows, replaced=kept["rows"],
                                                 outcome={"voices": record})
        if refused:
            raise TranscribeFault(refused, f"meeting {meeting_id} was deleted, changed, or someone said no meanwhile")
    return {"meeting_id": meeting_id, "voices": record["voices"], "lines_labelled": len(given),
            "two_at_once": record["two_at_once"], "beta": CONSENT["beta"]}


async def rename_voice(*, store: Any, user_id: int, meeting_id: int, voice: int, name: Optional[str]) -> dict:
    """Give «Voice N» a name a person chose, for this meeting only; ``name`` None or empty puts «Voice N» back."""
    if voice < 1 or voice > 64:
        raise TranscribeFault("not_found", f"there is no voice {voice}")
    name = (name or "").strip() or None
    if name is not None and (len(name) > 100 or any(ord(c) < 32 for c in name)):
        raise TranscribeFault("bad_name", "a name is up to 100 characters on one line")
    async with _held(store, user_id, meeting_id, counted=False) as run_id:
        kept = await store.speech_rows(meeting_id)
        record = _record(kept.get("voices"))
        if record.get("state") != "labelled":
            raise TranscribeFault("not_found", f"meeting {meeting_id} has no voices")
        names = {k: v for k, v in (record.get("names") or {}).items() if k != str(voice)}
        if name is not None:
            names[str(voice)] = name
        shown = {**{str(v): label(v) for v in range(1, 65)}, **names}
        rows, changed = [], 0
        for row in kept["rows"]:
            row = dict(row)
            given = (record.get("labels") or {}).get(row["segment_id"])
            if given is not None and " and " not in given:
                new = shown[given.removeprefix("Voice ")]
                changed += new != row.get("speaker")
                row["speaker"] = new
            rows.append(row)
        record["names"] = names
        refused = await store.replace_transcript(meeting_id, run_id, rows, replaced=kept["rows"],
                                                 outcome={"voices": record})
        if refused:
            raise TranscribeFault(refused, f"meeting {meeting_id} was deleted, changed, or someone said no meanwhile")
    return {"meeting_id": meeting_id, "voice": voice, "name": name, "lines_changed": changed}


async def refuse_voices(*, store: Any, user_id: int, meeting_id: int) -> dict:
    """Someone in the room said no: the labels already made are removed at once and none are made again."""
    done = await store.refuse_voices(user_id, meeting_id)
    if done is None:
        raise TranscribeFault("not_found", f"meeting {meeting_id} not found for this user")
    return {"meeting_id": meeting_id, "refused": True, "lines_restored": done["lines_restored"]}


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


def separator_for(url: Optional[str], token: Optional[str], model: Optional[str], owned: bool) -> HttpSeparator:
    """The separator beside the speech backend this deployment operates; a person's own backend is not used."""
    if url and not owned:
        raise TranscribeFault("own_backend", "voices are told apart only by this deployment's service, and your "
                                             "bots use your own")
    return HttpSeparator(url, token=token)
