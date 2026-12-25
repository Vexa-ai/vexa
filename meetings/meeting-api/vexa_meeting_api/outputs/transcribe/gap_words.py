"""The words of sound that was captured live and never transcribed, taken from the meeting's recording.

The bot reports such sound when its meeting ends (``meeting.data.transcript_gaps``): the speech backend refused it
or did not answer. A pass takes meetings that ended with such gaps and have a recording, cuts just those stretches
out of it, has them transcribed, and adds the words. A row the transcript has is never changed, and a meeting
without gaps is never touched.

Nobody is charged for it: the sound goes to this deployment's own backend, with the deployment's own credential,
and nothing that a meeting is billed by is written. A person's own backend is never called.
"""
from __future__ import annotations

import asyncio
import contextlib
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.finalize import finalize_master
from vexa_meeting_api.outputs.transcribe import gap_ranges
from vexa_meeting_api.outputs.transcribe.service import RUN_LEASE_SEC, TOTAL_SEC
from vexa_meeting_api.outputs.transcribe.speakers import spoken_spans
from vexa_meeting_api.outputs.upload import audio
from vexa_meeting_api.outputs.upload.audio import Ask, UploadFault

#: Seconds of sound taken from one meeting before its words are stored; the rest follows in the next step.
STEP_SEC = 600
#: Meetings that ended longer ago are not taken.
OLDEST = timedelta(hours=24)
#: A pass starts no step later than this many seconds after it began.
PASS_SEC = 300
#: A stretch counts as heard when the recording held at least this share of it.
_HEARD_SHARE = 0.8

#: The ``Ask`` for a language, over this deployment's own backend.
AskIn = Callable[[Optional[str]], Ask]


class GapWords:
    """One pass: ``await GapWords(...)()``."""

    def __init__(self, store: Any, repo: Any, storage: Any, ask_in: AskIn, *,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.store, self.repo, self.storage, self.ask_in, self.now = store, repo, storage, ask_in, now

    async def __call__(self) -> None:
        began = time.monotonic()
        for meeting in await self.store.meetings_with_gaps(self.now() - OLDEST, self.now()):
            if time.monotonic() - began > PASS_SEC:
                return
            await self._step(meeting["user_id"], meeting["id"])

    async def _step(self, user_id: int, meeting_id: int) -> None:
        run = await self.store.start_gap_fill(meeting_id, self.now(), lease_sec=RUN_LEASE_SEC)
        if run is None:
            return            # still being stored, or somebody transcribes it: the next pass sees it again
        run_id, gaps, fill = run["run_id"], run["gaps"], run["fill"]
        try:
            async with asyncio.timeout(TOTAL_SEC):
                rows, heard, heard_in, done_to, left = await self._transcribe(
                    meeting_id, gaps, fill.get("done_to", 0.0))
        except Exception as e:  # noqa: BLE001: whatever failed, the meeting is given back and waits
            why = e.kind if isinstance(e, UploadFault) else "timeout" if isinstance(e, TimeoutError) else type(e).__name__
            await self.store.fail_gap_fill(meeting_id, run_id)
            log_event("transcript_gap_words_failed", audience="system", level="warning", span="transcribe",
                      user_id=user_id, meeting_id=str(meeting_id), fields={"reason": why, "tries": fill["tries"]})
            return
        seconds = round(sum(b - a for a, b in heard), 1)
        fill = {"done": not left, "done_to": done_to, "at": _iso(self.now()),
                "seconds": round(fill.get("seconds", 0) + seconds, 1),
                "segments": fill.get("segments", 0) + len(rows)}
        stored = await self.store.save_gap_fill(
            meeting_id, run_id, fill, rows=rows, gaps=gap_ranges.without(gaps, heard), heard_in=heard_in)
        log_event("transcript_gap_words_added" if stored else "transcript_gap_words_not_kept",
                  audience="system", span="transcribe", user_id=user_id, meeting_id=str(meeting_id),
                  fields={"segments": len(rows), "seconds": seconds, "finished": not left})

    async def _transcribe(self, meeting_id: int, gaps: list, done_to: float) -> tuple:
        """The new rows, the stretches that were heard, the ids of the recordings that held them, how far the gaps
        are done, and whether any follow."""
        stretches, upto = gap_ranges.next_stretches(gaps, done_to, STEP_SEC)
        left = bool(gap_ranges.next_stretches(gaps, upto, STEP_SEC)[0])
        rows: list = []
        heard: list = []
        heard_in: set = set()
        if not stretches:
            return rows, heard, heard_in, upto, False
        if await self.store.transcribed_since(meeting_id, stretches[0][0]):
            return rows, heard, heard_in, upto, False      # that transcript has the missing words
        kept = await self.store.speech_rows(meeting_id)
        spoken = spoken_spans(kept)
        ask = self.ask_in(_language_of(kept["rows"]))
        with tempfile.TemporaryDirectory(prefix="gap-words-") as folder:
            async for recording_id, started, recording in self._recordings(meeting_id, Path(folder)):
                for start, end in stretches:
                    if end <= started:
                        continue
                    begin = max(start, started)
                    pcm = Path(folder) / "stretch.pcm"
                    had = await asyncio.to_thread(audio.cut, recording, pcm, begin - started, end - begin)
                    if had < _HEARD_SHARE * (end - begin):
                        continue
                    words = [{**s, "start": begin + s["start"], "end": begin + s["end"]}
                             for s in await audio.transcribe(pcm, ask)]
                    heard.append((begin, end))
                    heard_in.add(recording_id)
                    rows += [{"segment_id": f"gap:{round(s['start'] * 1000)}", "start": s["start"], "end": s["end"],
                              "text": s["text"].strip(), "language": s["language"], "source": "recording",
                              "speaker": gap_ranges.speaker_in(gaps, s["start"], s["end"])}
                             for s in gap_ranges.new_words(words, (begin, end), spoken)]
        return rows, heard, heard_in, upto, left

    async def _recordings(self, meeting_id: int, folder: Path):
        """Each recording of the meeting whose start is known by the bot's clock, as (its id, that moment, a file)."""
        for rec in await self.repo.get_recordings(meeting_id):
            sound = next((m for m in rec.get("media_files") or [] if m.get("type") == "audio"), None)
            if sound is None or not sound.get("capture_started_at_ms") or rec.get("deletion_pending"):
                continue
            key = await finalize_master(self.repo, self.storage, meeting_id=meeting_id,
                                        recording_id=rec.get("id"), media_type="audio")
            if key is None:
                continue
            path = folder / "recording"
            if not (size := await self.storage.size(key)):
                continue
            # Piece by piece: a recording can be larger than the memory this service has left.
            written = 0
            async with contextlib.aclosing(await self.storage.open_range(key, 0, size - 1)) as pieces:
                with path.open("wb") as file:
                    async for piece in pieces:
                        written += len(piece)
                        file.write(piece)
            if written != size:
                # The size and the bytes are two reads: the file was made again between them.
                raise RuntimeError(f"recording changed while it was copied: {written} of {size} bytes")
            yield rec.get("id"), sound["capture_started_at_ms"] / 1000, path


def _language_of(rows: list) -> Optional[str]:
    """The language most of the transcript is in, by its words' length; None lets the backend tell."""
    said = Counter()
    for row in rows:
        if row.get("language"):
            said[row["language"]] += len(row.get("text") or "")
    return said.most_common(1)[0][0] if said else None


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")
