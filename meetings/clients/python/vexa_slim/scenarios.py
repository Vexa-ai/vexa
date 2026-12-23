"""Validation scenarios — high-level flows built ON the Slim SDK. The messy bits (segment formatting,
the verdict rules) live in their own small functions so each scenario reads as a list of steps."""
from __future__ import annotations

import json

import httpx

from .client import Slim


def format_segment(seg: dict) -> str:
    """A one-line trace string for a transcript segment."""
    return f"    · [{seg.get('speaker') or '?'}] {(seg.get('text') or '')[:80]}"


def verdict(segments: int) -> "tuple[int, str]":
    """Map the segment count → (exit_code, human verdict line). The one place the pass/fail rules live."""
    if segments == 0:
        return 3, ("? INCONCLUSIVE · no transcript flowed — the bot isn't in the meeting (or wrong "
                   "native_id). Send a bot / pick a live meeting and retry.")
    return 0, f"✓ PASS · transcript flowed ({segments} segs)."


async def run_transcript(slim: Slim, native: str, *, platform: str = "google_meet",
                         seconds: float = 45.0, send_bot_url: "str | None" = None) -> int:
    """Validate the live-transcript path end-to-end through the gateway. Reads as 4 steps."""
    print(f"── live-transcript validation · native={native} platform={platform} ──\n")

    # 1 · the key resolves
    try:
        me = await slim.auth_me()
        print(f"[1] auth OK · {me.get('email') or me.get('user_id')}")
    except httpx.HTTPError as e:
        print(f"[1] FAIL · the gateway does not resolve this key: {e}")
        return 2

    # 2 · (optional) put a bot in the meeting so a transcript flows
    if send_bot_url:
        try:
            res = await slim.meetings.send_bot(native, url=send_bot_url, platform=platform)
            print(f"[2] bot requested · {json.dumps(res)[:200]}")
        except httpx.HTTPStatusError as e:
            print(f"[2] WARN · send-bot failed ({e.response.status_code}); a transcript must already flow")
    else:
        print("[2] skip send-bot (expecting a live transcript already on this meeting)")

    # 3 · follow the transcript, printing a compact trace
    print(f"[3] following the transcript for {seconds:.0f}s …")
    segments = await slim.meetings.watch(native, seconds=seconds, platform=platform,
                                         on_segment=lambda s: print(format_segment(s)))

    # 4 · verdict
    rc, line = verdict(len(segments))
    print(f"\n── verdict ──\n  {line}")
    return rc
