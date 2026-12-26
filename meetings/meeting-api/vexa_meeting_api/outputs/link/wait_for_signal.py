"""One call that waits until a line of the meeting is worth an agent's turn: Claude is addressed, or something to note was said."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Callable, Literal, Optional

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from vexa_meeting_api.doors.inbound.caller import member_workspaces_of, resolve_user_id
from vexa_meeting_api.doors.inbound.regime import shared_meeting_readable
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore
from vexa_meeting_api.outputs.transcripts.read import TranscriptReads

#: `wait_for_signal`: a line ADDRESSES Claude when it says its name as a word, either spelling.
ADDRESSED = re.compile(r"(?<!\w)(?:claude|клод)(?!\w)", re.IGNORECASE)

#: `wait_for_signal` with `notes=1`: a line is NOTED when it carries what the meeting page should keep —
#: a decision, a commitment, a price, a date, or a name not heard before in the call. Word rules, no
#: model is called, English and Russian.
_DAYS = (r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
         r"понедельник\w*|вторник\w*|сред[ауые]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|завтра")

NOTED_RULES = (
    ("decision", re.compile(
        r"\b(?:decided|decide on|agreed|agree on|let's go with|we(?:'ll| will) go with|approved|signed off|"
        r"settled on|договорились|решили|решено|согласовали|утвердили|остановимся на|остановились на)\b",
        re.IGNORECASE)),
    ("commitment", re.compile(
        r"\b(?:i(?:'ll| will)|we(?:'ll| will)|i'm going to) (?:send|share|do|prepare|write|draft|check|"
        r"follow|get|set up|book|call|email|review|fix|ship|own|handle|take)\b|\baction items?\b|"
        r"\bnext steps?\b|\bfollow[- ]up\b|\bby (?:" + _DAYS + r"|end of (?:the )?(?:day|week|month))\b|"
        r"\b(?:беру на себя|сделаю|пришлю|отправлю|подготовлю|напишу|проверю|созвонимся)\b|"
        r"\bдо (?:" + _DAYS + r")\b", re.IGNORECASE)),
    ("price", re.compile(
        r"[$€£₽]\s?\d|\b\d[\d,.]*\s?(?:k|dollars?|euros?|bucks|usd|eur|gbp|percent|руб\w*|тыс\w*|"
        r"долл\w*|евро|процент\w*)\b|\d\s?%", re.IGNORECASE)),
    ("date", re.compile(
        r"\b(?:" + _DAYS + r"|january|february|march|april|june|july|august|september|october|"
        r"november|december|next (?:week|month|quarter)|deadline|q[1-4]|январ\w*|феврал\w*|март\w*|"
        r"апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|"
        r"дедлайн|срок\w*)\b|\b\d{1,2}(?:st|nd|rd|th)\b", re.IGNORECASE)),
)

#: A name: a capitalized word in the middle of a sentence (people, companies, projects).
_MID_SENTENCE_NAME = re.compile(r"(?<=[\w,;:] )([A-ZА-ЯЁ][\w'’-]{2,})")

_NOT_NAMES = frozenset({"claude", "клод", "i'm", "i'll", "i've", "i'd", "okay", "ok", "vexa"})

#: The fewest seconds between two `noted` answers for one meeting: what is noted in between waits and
#: comes in the next answer, so the agent updates the page about once a minute, not on every line.
NOTED_MIN_GAP_S = 60

#: The most noted lines one answer carries (the newest; the first answer may catch up a whole call).
NOTED_MAX_LINES = 40


def _names(text: str) -> set:
    date = NOTED_RULES[-1][1]
    return {m.lower() for m in _MID_SENTENCE_NAME.findall(text)
            if m.lower() not in _NOT_NAMES and not date.fullmatch(m)}


def noted_lines(segments: list, start: int) -> list:
    """The lines from `start` on that carry something for the meeting page, each with its kinds."""
    known: set = set()
    found = []
    for i, seg in enumerate(segments):
        text = str(seg.get("text") or "")
        names = _names(text)
        if i >= start:
            kinds = [kind for kind, rule in NOTED_RULES if rule.search(text)]
            if names - known:
                kinds.append("new")
            if kinds:
                found.append({"index": i, "speaker": seg.get("speaker"), "text": seg.get("text"),
                              "start": seg.get("start"), "kinds": kinds})
        known |= names | {str(seg.get("speaker") or "").lower()}
    return found[-NOTED_MAX_LINES:]


def first_unfinished(segments: list) -> int:
    """The index of the first line still being spoken, or the count when every line is finished. Several
    unfinished lines can become one, so what stands after the first of them still moves. One without words, or
    one whose finished line is there already, counts too: it leaves the list, and a position after it would
    skip a line."""
    return next((i for i, seg in enumerate(segments)
                 if seg.get("completed") is False and seg.get("source") != "chat"), len(segments))


#: The longest one wait may block. Under the gateway's buffered forward (30 s), so the gateway's
#: answer, not its timeout, is what a caller sees.
SIGNAL_WAIT_MAX_S = 25

#: How often a waiting call re-reads the transcript.
SIGNAL_POLL_S = 2.0


def build_router(store: TranscriptStore, reads: TranscriptReads, *, log_event: Callable[..., dict]) -> APIRouter:
    """The one waiting route."""
    router = APIRouter()

    # --- GET /transcripts/{platform}/{native_meeting_id}/signal → wait for Claude to be addressed.
    # The connector-only listener (no Claude Code plugin): one call blocks until a line names Claude,
    # the meeting ends, or the wait is over — so an agent wakes a few times a minute, not per poll.
    # Deterministic on purpose: no model reads the lines here.
    @router.get("/transcripts/{platform}/{native_meeting_id}/signal")
    async def wait_for_signal(
        platform: str,
        native_meeting_id: str,
        request: Request,
        since_index: int = Query(0, ge=0, description=(
            "The first segment index not yet judged: 0 to start, then the `next_index` of the "
            "previous answer.")),
        timeout_sec: int = Query(SIGNAL_WAIT_MAX_S, ge=1, le=SIGNAL_WAIT_MAX_S, description=(
            f"How long to wait for a line addressed to Claude (1-{SIGNAL_WAIT_MAX_S} s).")),
        listener: bool = Query(False, description=(
            "This call is a listener's (`vexa-listen`): stamp the meeting's `listener_state` / "
            "`listener_ts` so the panel shows it is being listened to.")),
        notes: bool = Query(False, description=(
            "Also wake with `noted` on decisions, commitments, prices, dates and new names, at most "
            f"once per {NOTED_MIN_GAP_S} s per meeting (the meeting's owner only): so the agent "
            "keeps the meeting page and its entities current during the call.")),
        format: Literal["json", "text"] = Query("json", description=(
            "`text`: the first line is `<signal> <next_index>`, then one `speaker: text` line per "
            "addressed line, or `[kinds] speaker: text` per noted line — for a shell script.")),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        """Wait until someone in a live meeting addresses Claude by name, then return those lines.

        Follow a live call without polling: call it in a loop, passing `next_index` back as
        `since_index`, and speak only when `signal` is `addressed`. It blocks up to `timeout_sec`
        and answers with ONE of: `addressed` — `lines` holds only the new lines that say "Claude"
        (or «Клод») as a word; `quiet` — nothing addressed Claude, `new_lines` counts what was said;
        `ended` — the meeting is over (any addressed lines in the last stretch included). With
        `notes`, also `noted` — `noted` holds the new lines worth keeping on the meeting page, each
        with its `kinds` (decision, commitment, price, date, new); at most one such answer a minute,
        the lines in between batched into it. A line is judged once it is finished, in order:
        `next_index` stops at the first line still being spoken, and that line and what follows it
        come in a later answer. Read the whole transcript with get_meeting_transcript when you need
        the context."""
        # Anyone the call is shared with listens: its owner,
        # a person it was shared with, a member of the workspace it is bound to — the finished-
        # transcript rule, re-checked on every re-read, so a removed person gets 404 within one tick.
        # `listener` and `notes` write onto the meeting, so they act only for its OWNER (`owned`); for
        # anyone else they are ignored. (The docstring is the MCP tool's description.)
        user_id = resolve_user_id(x_user_id)
        deadline = time.monotonic() + timeout_sec
        # Where noting stands for this meeting lives on the meeting itself (`listener_noted_index`,
        # `listener_noted_ts`), so a restarted script, or another chat, carries on where it left off.
        notes_from: Optional[int] = None
        notes_ready = False
        noted: list = []
        read_noted = False
        running: Optional[int] = None
        owned = False
        while True:
            named, named_owned = await reads.room_transcript_owned(user_id, platform, native_meeting_id,
                                                                   x_user_workspaces, "transcripts.signal")
            # The wait stays with the meeting it heard running: when that one ends, its link may name
            # another. Read by its own id, access is decided again.
            same = None
            if running is not None and named.get("id") != running:
                same = await store.get_transcript_by_id(user_id, running, member_workspaces_of(x_user_workspaces))
            doc, owned = (named, named_owned) if same is None else (same, owned)
            if doc.get("status") in BOT_RUNNING_STATUSES:
                running = doc.get("id")
            shared_meeting_readable(request, doc)
            if not read_noted:
                await read_log.note_read(request, read_log.LIVE, read_log.What(doc.get("id")))
                read_noted = True
            if notes and owned and notes_from is None and doc.get("id") is not None:
                row = await store.annotate_meeting(user_id, int(doc["id"]), metadata={})
                meta = ((row or {}).get("data") or {}).get("metadata") or {}
                notes_from = int(meta.get("listener_noted_index") or 0)
                notes_ready = row is not None and "error" not in row
                last = int(meta.get("listener_noted_ts") or 0)
            segments = doc.get("segments") or []
            ended = doc.get("status") in ("completed", "failed")
            # Nobody goes on speaking in a meeting that is over: its last lines are judged as they stand.
            judged = len(segments) if ended else first_unfinished(segments)
            start = min(since_index, judged)
            addressed = [{"index": i, "speaker": seg.get("speaker"), "text": seg.get("text"),
                          "start": seg.get("start")}
                         for i, seg in enumerate(segments[start:judged], start)
                         if ADDRESSED.search(str(seg.get("text") or ""))]
            if notes_ready and time.time() * 1000 - last >= NOTED_MIN_GAP_S * 1000:
                noted = noted_lines(segments[:judged], min(notes_from or 0, judged))
            if addressed or ended or noted or time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(SIGNAL_POLL_S, max(0.0, deadline - time.monotonic())))
        signal = "addressed" if addressed else "ended" if ended else "noted" if noted else "quiet"
        stamp: dict = {}
        if listener and owned:
            # The listener's heartbeat: every call (at most SIGNAL_WAIT_MAX_S apart) restamps it.
            stamp.update({"listener_state": "off" if ended else "listening",
                          "listener_ts": int(time.time() * 1000), "listener_mode": "script"})
        if signal == "noted" and owned:
            stamp.update({"listener_noted_index": judged,
                          "listener_noted_ts": int(time.time() * 1000)})
        if stamp and doc.get("id") is not None:
            try:
                await store.annotate_meeting(user_id, int(doc["id"]), metadata=stamp)
            except Exception:  # noqa: BLE001 — the signal is answered whether or not the stamp lands
                pass
        log_event("transcript_signal", audience="user", span="transcripts.signal", user_id=user_id,
                  meeting_id=f"{platform}/{native_meeting_id}",
                  fields={"signal": signal, "new_lines": judged - start})
        if format == "text":
            body = "\n".join([f"{signal} {judged}"]
                              + [f"{a['speaker'] or '?'}: {a['text'] or ''}" for a in addressed]
                              + ([f"[{','.join(n['kinds'])}] {n['speaker'] or '?'}: {n['text'] or ''}"
                                  for n in noted] if signal == "noted" else []))
            return PlainTextResponse(body + "\n")
        return JSONResponse(content={
            "platform": platform, "native_meeting_id": native_meeting_id,
            "status": doc.get("status"), "signal": signal, "lines": addressed,
            "noted": noted if signal == "noted" else [],
            "new_lines": judged - start, "next_index": judged})

    return router
