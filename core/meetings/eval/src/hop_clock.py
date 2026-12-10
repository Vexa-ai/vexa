#!/usr/bin/env python3
"""hop_clock — where live transcription latency goes, one hop at a time (DoD #3 of the bot objective).

The reference for every hop is the segment's OWN end time (``absolute_end_time``, else ``end`` in
epoch seconds), never when a speaker was launched. Every clock below must run on one host (bbb:
bot containers, Redis, gateway and this script share one kernel clock).

Hops, in the order a segment travels (owner in brackets):

  end → stt_sent        [Bots]   speech ended → the audio window holding it went to the STT
  stt_sent → stt_back   [Speed]  STT request round trip                    (bot log ``[STT-TIMING]``)
  stt_back → published  [Bots]   STT answer → bot XADD + PUBLISH            (stream entry id, ms)
  published → redis     [Speed]  bot PUBLISH → a Redis subscriber sees it  (the gateway's input)
  redis → ws            [Speed]  gateway fan-in → a live /ws client receives it
  published → stored    [Speed]  collector ingest (its ``:mutable`` frame) — off the live path:
                                 the WS client already got the bot's own frame

and the two end-to-end numbers the DoD names: ``end → ws`` for the first frame that carried the
segment's confirmed text, and ``end → ws`` for the first DRAFT frame of the same speaker that covered
that end time (what a live reader sees first).

Run while a meeting is live (stop with Ctrl-C or ``--duration``):

  uv run --with websockets --with redis python3 hop_clock.py record \\
      --ws ws://localhost:8056/ws --api-key "$KEY" --platform google_meet --native-id abc-defg-hij \\
      --redis redis://localhost:6379/0 --meeting-id 123 --out run.jsonl --duration 600
  docker logs <bot container> > bot.log 2>&1
  python3 hop_clock.py report run.jsonl --bot-log bot.log [--platform-label meet]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime
from typing import Any, Optional

STREAM = "transcription_segments"


def now_ms() -> float:
    return time.time() * 1000.0


def seg_end_ms(seg: dict) -> Optional[float]:
    a = seg.get("absolute_end_time")
    if isinstance(a, str) and a:
        try:
            return datetime.fromisoformat(a.replace("Z", "+00:00")).timestamp() * 1000.0
        except ValueError:
            pass
    e = seg.get("end")
    if isinstance(e, (int, float)) and e > 1e9:  # epoch seconds
        return float(e) * 1000.0
    return None


def frame_segments(frame: dict) -> list[tuple[dict, str]]:
    """(segment, path) pairs in one ``:mutable`` frame. ``path`` = bot | collector: the collector's
    frame stamps ``ts`` and ``meeting.native_id``; the bot's own live frame does not."""
    if frame.get("type") != "transcript":
        return []
    path = "collector" if "ts" in frame else "bot"
    out: list[tuple[dict, str]] = []
    if isinstance(frame.get("segment"), dict):
        out.append((frame["segment"], path))
    for k in ("confirmed", "pending"):
        for s in frame.get(k) or []:
            if isinstance(s, dict):
                out.append((s, path))
    return out


# ── record ──────────────────────────────────────────────────────────────────────────────────────

async def record(a: argparse.Namespace) -> None:
    import redis.asyncio as aioredis
    import websockets

    out = open(a.out, "a", buffering=1)

    def emit(kind: str, t: float, payload: Any, **extra: Any) -> None:
        out.write(json.dumps({"kind": kind, "t_ms": t, "payload": payload, **extra}) + "\n")

    r = aioredis.from_url(a.redis)
    stop_at = time.time() + a.duration if a.duration else None
    start_id = f"{int(now_ms())}-0"

    async def ws_leg() -> None:
        headers = {"X-API-Key": a.api_key}
        try:
            conn = websockets.connect(a.ws, additional_headers=headers, max_size=None)
        except TypeError:  # older websockets
            conn = websockets.connect(a.ws, extra_headers=headers, max_size=None)
        async with conn as ws:
            await ws.send(json.dumps({"action": "subscribe",
                                      "meetings": [{"platform": a.platform, "native_id": a.native_id}]}))
            async for raw in ws:
                t = now_ms()
                try:
                    emit("ws", t, json.loads(raw))
                except ValueError:
                    emit("ws_raw", t, raw)

    async def redis_leg() -> None:
        ps = r.pubsub()
        await ps.subscribe(f"tc:meeting:{a.meeting_id}:mutable")
        async for m in ps.listen():
            if m.get("type") != "message":
                continue
            t = now_ms()
            data = m["data"].decode() if isinstance(m["data"], bytes) else m["data"]
            try:
                emit("redis", t, json.loads(data))
            except ValueError:
                pass

    async def until_done() -> None:
        while stop_at is None or time.time() < stop_at:
            await asyncio.sleep(1)

    tasks = [asyncio.create_task(ws_leg()), asyncio.create_task(redis_leg())]
    try:
        await until_done()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        for t in tasks:
            t.cancel()
        # The durable leg: every stream entry this meeting wrote since we started (id = XADD ms).
        cursor = start_id
        while True:
            batch = await r.xrange(STREAM, min=cursor, max="+", count=1000)
            if not batch:
                break
            for mid, fields in batch:
                mid = mid.decode() if isinstance(mid, bytes) else mid
                f = {(k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
                     for k, v in fields.items()}
                try:
                    p = json.loads(f.get("payload") or "{}")
                except ValueError:
                    continue
                if str(p.get("meeting_id")) == str(a.meeting_id):
                    emit("stream", float(mid.split("-")[0]), p, id=mid)
            last = batch[-1][0]
            last = last.decode() if isinstance(last, bytes) else last
            ms, seq = last.split("-")
            cursor = f"{ms}-{int(seq) + 1}"
        await r.aclose()
        out.close()


# ── report ──────────────────────────────────────────────────────────────────────────────────────

STT_RE = re.compile(r"\[STT-TIMING\] req=(\d+) audio_s=([\d.]+) queued_ms=(\d+) sent_ms=(\d+) returned_ms=(\d+)")


def pct(xs: list[float], q: float) -> Optional[float]:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def build(events: list[dict], stt: list[tuple[float, float, float]]) -> list[dict]:
    """One row per confirmed segment_id: every hop's timestamp, ms."""
    rows: dict[str, dict] = {}
    drafts: list[tuple[float, str, float]] = []  # (ws receive, speaker, draft end) for first-text

    def row(sid: str) -> dict:
        return rows.setdefault(sid, {"segment_id": sid})

    for ev in events:
        k, t, p = ev["kind"], ev["t_ms"], ev["payload"]
        if k == "stream":
            if p.get("type") not in ("transcription", "transcript"):
                continue
            for s in p.get("segments") or []:
                if s.get("completed") and s.get("segment_id") and (s.get("text") or "").strip():
                    r = row(s["segment_id"])
                    r.setdefault("published", t)
                    r.setdefault("end", seg_end_ms(s))
                    r.setdefault("speaker", s.get("speaker_key") or s.get("speaker"))
        elif k in ("redis", "ws"):
            for s, path in frame_segments(p):
                sid = s.get("segment_id")
                if not sid or not (s.get("text") or "").strip():
                    continue
                if s.get("completed"):
                    r = row(sid)
                    r.setdefault(f"{k}_{path}", t)
                    r.setdefault("end", seg_end_ms(s))
                    r.setdefault("speaker", s.get("speaker_key") or s.get("speaker"))
                elif k == "ws":
                    e = seg_end_ms(s)
                    if e:
                        drafts.append((t, s.get("speaker_key") or s.get("speaker") or "", e))

    stt.sort(key=lambda x: x[2])
    out = []
    for r in rows.values():
        if not r.get("end") or not r.get("published"):
            continue
        # The STT request that produced it: the latest one this bot had answered before it published.
        prev = [x for x in stt if x[2] <= r["published"]]
        if prev:
            r["stt_sent"], r["stt_back"] = prev[-1][1], prev[-1][2]
        ws_first = min([v for k2, v in r.items() if k2.startswith("ws_")], default=None)
        r["ws"] = ws_first
        r["redis"] = r.get("redis_bot") or r.get("redis_collector")
        r["stored"] = r.get("redis_collector")
        # First text a reader saw: earliest draft frame of the same speaker whose end reached this
        # segment's end (minus 0.5 s slack for re-segmentation), else the confirmed frame itself.
        cand = [t for (t, spk, e) in drafts if spk == r.get("speaker") and e >= r["end"] - 500 and t <= (ws_first or 1e18)]
        r["ws_first_text"] = min(cand) if cand else ws_first
        out.append(r)
    return out


HOPS = [
    ("end → stt_sent", "end", "stt_sent", "Bots"),
    ("stt_sent → stt_back (STT)", "stt_sent", "stt_back", "Speed"),
    ("stt_back → published", "stt_back", "published", "Bots"),
    ("published → redis sub", "published", "redis", "Speed"),
    ("redis sub → ws client", "redis", "ws", "Speed"),
    ("published → collector stored", "published", "stored", "Speed (off live path)"),
    ("END-TO-END end → ws (confirmed)", "end", "ws", "both"),
    ("END-TO-END end → ws (first text)", "end", "ws_first_text", "both"),
]


def report(a: argparse.Namespace) -> None:
    events = [json.loads(l) for l in open(a.run) if l.strip()]
    stt: list[tuple[float, float, float]] = []
    if a.bot_log:
        for line in open(a.bot_log, errors="replace"):
            m = STT_RE.search(line)
            if m:
                stt.append((float(m.group(3)), float(m.group(4)), float(m.group(5))))
    rows = build(events, stt)
    label = a.platform_label or a.run
    print(f"## {label} — {len(rows)} confirmed segments, {len(stt)} STT requests")
    print("| hop | owner | n | p50 s | p90 s |")
    print("|---|---|---|---|---|")
    for name, f, t, owner in HOPS:
        xs = [(r[t] - r[f]) / 1000.0 for r in rows if r.get(f) is not None and r.get(t) is not None]
        p50, p90 = pct(xs, 0.5), pct(xs, 0.9)
        fmt = lambda v: "—" if v is None else f"{v:.2f}"
        print(f"| {name} | {owner} | {len(xs)} | {fmt(p50)} | {fmt(p90)} |")
    if stt:
        d = [(b - s) / 1000.0 for (_q, s, b) in stt]
        g = [(s - q) / 1000.0 for (q, s, _b) in stt]
        print(f"\nall STT requests: round trip p50 {pct(d, .5):.2f} s p90 {pct(d, .9):.2f} s; "
              f"held at gate p50 {pct(g, .5):.2f} s p90 {pct(g, .9):.2f} s")
    if a.rows:
        with open(a.rows, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--ws", required=True)
    rec.add_argument("--api-key", required=True)
    rec.add_argument("--platform", required=True)
    rec.add_argument("--native-id", required=True)
    rec.add_argument("--redis", required=True)
    rec.add_argument("--meeting-id", required=True)
    rec.add_argument("--out", required=True)
    rec.add_argument("--duration", type=float, default=0)
    rep = sub.add_parser("report")
    rep.add_argument("run")
    rep.add_argument("--bot-log")
    rep.add_argument("--platform-label")
    rep.add_argument("--rows", help="write per-segment rows (jsonl) here")
    a = ap.parse_args()
    if a.cmd == "record":
        try:
            asyncio.run(record(a))
        except KeyboardInterrupt:
            pass
    else:
        report(a)


if __name__ == "__main__":
    sys.exit(main())
