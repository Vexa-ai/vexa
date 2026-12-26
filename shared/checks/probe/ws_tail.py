#!/usr/bin/env python3
"""ws_tail.py — subscribe to the gateway ``/ws`` feed and record every frame as JSONL.

The probe's live-transcript listener: it REUSES the stdlib WebSocket client the compose
stack proof already carries (``meetings/shared/deploy/compose/tests/_ws.py``) — the probe invents no new
client. ``journey.sh`` starts it BEFORE spawning the bot, so live transcript frames are
caught the moment the collector fans them out, and greps the JSONL afterwards.

usage: VEXA_API_KEY=<key> ws_tail.py <gateway_url> <platform> <native_id> <seconds> <out_file>

Writes one JSON object per line (the ``subscribed`` ack first, then each frame).
Exits 0 iff the subscribe ack arrived.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "meetings" / "shared" / "deploy" / "compose" / "tests"))
from _ws import WS  # noqa: E402 — the reused stdlib WS client

gateway, platform, native_id, seconds, out_file = sys.argv[1:6]
api_key = os.environ["VEXA_API_KEY"]  # not an argument: any process can read another's command line
ws_url = gateway.replace("http://", "ws://").replace("https://", "wss://").rstrip("/")

acked = False
with open(out_file, "w") as out:
    try:
        ws = WS(f"{ws_url}/ws", timeout=15, headers={"X-API-Key": api_key})
    except Exception as e:  # noqa: BLE001 — the probe reads this line as the failure evidence
        out.write(json.dumps({"type": "probe-error", "error": str(e)}) + "\n")
        sys.exit(1)
    # The listener starts BEFORE the spawn, so the first subscribe races meeting-row creation:
    # the collector's authorize refuses a row it cannot see yet, and a refused subscribe is
    # never acked (vexa#1354 — 3 of 5 station runs). Re-send until acked: subscribe is
    # idempotent server-side, so the retry converges the moment the row becomes visible.
    def _subscribe():
        ws.send_text(json.dumps({"action": "subscribe",
                                 "meetings": [{"platform": platform, "native_id": native_id}]}))
    _subscribe()
    last_sub = time.time()
    deadline = time.time() + float(seconds)
    while time.time() < deadline:
        if not acked and time.time() - last_sub >= 5.0:
            _subscribe()
            last_sub = time.time()
        try:
            raw = ws.recv_text(timeout=min(5.0, max(0.5, deadline - time.time())))
        except TimeoutError:
            continue
        except Exception:  # noqa: BLE001 — closed by peer / handshake torn down → stop tailing
            break
        try:
            frame = json.loads(raw)
        except ValueError:
            frame = {"type": "raw", "raw": raw[:500]}
        out.write(json.dumps(frame) + "\n")
        out.flush()
        if frame.get("type") == "subscribed":
            acked = True
    ws.close()
sys.exit(0 if acked else 1)
