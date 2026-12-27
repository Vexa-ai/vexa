"""The headless voice-note client (#1783): what Minutes does, from a WAV file. Starts a voice note
through the gateway (`POST /bots {"platform":"voice_note"}`), streams the file's audio over
`WS /voice-notes/{id}/stream` as capture.v1 frames at real-time pace, says Stop, then waits for the
bot to end the note and reads its transcript. Prints one JSON report, and exits 1 unless audio was
acknowledged, the note completed and it has a transcript; `stream_error` holds the server's refusal word.

Against any running Vexa, with the API alone (the key in E2E_API_KEY):

    python client.py --gateway http://localhost:18056 --wav speech.wav

`run.sh` also gives `--bot-log-dir` and E2E_REDIS_URL; then the end and the text are read where the bot wrote them, its log
and the `transcription_segments` stream.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import struct
import sys
import time
import wave


def read_pcm16k(path: str) -> list[float]:
    with wave.open(path, "rb") as w:
        assert w.getnchannels() == 1 and w.getframerate() == 16000 and w.getsampwidth() == 2, \
            "the WAV must be mono 16 kHz 16-bit (ffmpeg -ar 16000 -ac 1 -sample_fmt s16)"
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    return [s / 32768.0 for s in struct.unpack(f"<{n}h", raw)]


def frame(ts_ms: float, pcm: list[float]) -> bytes:
    return struct.pack("<id", 0, ts_ms) + struct.pack(f"<{len(pcm)}f", *pcm)


async def from_the_api(a, key: str, native: str) -> tuple[str | None, list[dict]]:
    """The note's last status and segments, as `GET /transcripts/voice_note/{id}` gives them."""
    import httpx

    body: dict = {}
    async with httpx.AsyncClient(base_url=a.gateway, headers={"x-api-key": key}, timeout=30) as http:
        for _ in range(int(a.wait)):
            r = await http.get(f"/transcripts/voice_note/{native}")
            r.raise_for_status()
            body = r.json()
            if body["status"] in ("completed", "failed"):
                break
            await asyncio.sleep(1)
    return body.get("status"), [s for s in body.get("segments") or [] if s.get("text")]


async def from_the_bot(a, mid: int) -> tuple[str | None, list[dict]]:
    """The bot's terminal line in its log, and the segments it wrote to Redis."""
    import redis.asyncio as aioredis

    # The bot drains the stream, flushes the lane and reports its terminal state; its log says which.
    status = None
    for _ in range(int(a.wait)):
        for name in os.listdir(a.bot_log_dir):
            with open(os.path.join(a.bot_log_dir, name), errors="replace") as f:
                for line in f:
                    if f"mtg-{mid}-" in name and "orchestrator: emitting completed" in line:
                        status = line.split("emitting ", 1)[1].strip()
        if status:
            break
        await asyncio.sleep(1)
    r = aioredis.from_url(os.environ["E2E_REDIS_URL"], decode_responses=True)
    segs = {}
    for _id, fields in await r.xrange("transcription_segments", "-", "+"):
        p = json.loads(fields.get("payload", "{}"))
        if str(p.get("meeting_id")) != str(mid):
            continue
        for s in p.get("segments") or [p]:
            if s.get("text"):
                segs[s.get("segment_id") or _id] = s
    return status, list(segs.values())


async def run(a) -> dict:
    import httpx
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed

    key = os.environ["E2E_API_KEY"]
    async with httpx.AsyncClient(base_url=a.gateway, headers={"x-api-key": key}, timeout=30) as http:
        r = await http.post("/bots", json={"platform": "voice_note", "speaker_name": "E2E"})
        r.raise_for_status()
        note = r.json()
    native, mid = note["native_meeting_id"], note["id"]
    pcm = read_pcm16k(a.wav)
    sent_sec = len(pcm) / 16000
    ws_url = a.gateway.replace("http", "ws", 1) + f"/voice-notes/{native}/stream"
    t0 = time.time() * 1000
    frames, acked, refused = 0, None, None

    def heard(msg: dict) -> bool:
        """Keeps what the server said; True once it has ended the stream (stopped, or a refusal)."""
        nonlocal acked, refused
        if "received_sec" in msg:
            acked = msg["received_sec"]
        if msg.get("type") == "error":
            refused = msg.get("error") or "error"
        return msg.get("type") in ("stopped", "error")

    async def answer(ws) -> dict:
        return json.loads(await asyncio.wait_for(ws.recv(), a.wait))

    ended = False
    async with connect(ws_url, additional_headers={"x-api-key": key}) as ws:
        try:
            ended = heard(await answer(ws))

            async def listen() -> None:
                """Reads while the sound goes out: a socket nobody reads stops answering pings and is closed after 40 s."""
                nonlocal ended
                async for raw in ws:
                    if heard(json.loads(raw)):
                        ended = True
                        return

            if not ended:
                listener = asyncio.create_task(listen())
                try:
                    step = 1600
                    for off in range(0, len(pcm), step):
                        await ws.send(frame(t0 + off / 16.0, pcm[off:off + step]))
                        frames += 1
                        await asyncio.sleep(0.1 / a.speed)
                    await ws.send(json.dumps({"type": "stop"}))
                except ConnectionClosed:
                    pass   # a refusal closes the socket; its word is still read below
                await asyncio.wait_for(listener, a.wait)
                if not ended:
                    refused = refused or "the socket closed before the note was stopped"
        except ConnectionClosed:
            pass
        except asyncio.TimeoutError:
            refused = refused or f"no stopped or close within {a.wait:g}s"
    stopped_at = time.time()
    # A note ends with a transcript only when audio got through and the stream was not refused, but for
    # max_duration, which saves the note and ends it.
    read_it = bool(acked) and refused in (None, "max_duration")
    status, segs = (None, []) if not read_it else (
        await from_the_bot(a, mid) if a.bot_log_dir else await from_the_api(a, key, native))
    ended_after = time.time() - stopped_at
    finals = sorted((s for s in segs if s.get("completed", True)), key=lambda s: s.get("start", 0))
    text = " ".join(s["text"].strip() for s in finals)
    covered = sum(max(0.0, float(s.get("end", 0)) - float(s.get("start", 0))) for s in finals)
    return {
        "ok": bool(finals) and (acked or 0) > 0 and str(status or "").startswith("completed"),
        "stream_error": refused, "meeting_id": mid, "native_meeting_id": native, "frames": frames,
        "seconds_sent": round(sent_sec, 2), "seconds_acknowledged": acked,
        "bot_terminal": status, "seconds_to_completed": round(ended_after, 1),
        "segments": len(finals), "seconds_transcribed": round(covered, 2),
        "speakers": sorted({s.get("speaker") for s in finals if s.get("speaker")}),
        "text": text,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateway", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--wait", type=float, default=180)
    ap.add_argument("--bot-log-dir")
    report = asyncio.run(run(ap.parse_args()))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
