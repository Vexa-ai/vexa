"""client.py against a fake server: it says what happened, and exits 0 only for a completed note with a transcript.

    python test_client.py        (needs httpx and websockets)

The voice-note socket is a real websockets server on the loopback address; the HTTP calls go to an httpx mock
transport put in place before client.py runs as a script.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import wave

from websockets.asyncio.server import serve

HERE = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join(HERE, "client.py")

# Runs client.py as __main__ with the HTTP calls answered here: the note is made, and its transcript is the
# segments given as the first argument.
WRAPPER = """
import httpx, json, runpy, sys
segments = json.loads(sys.argv[1])
def answer(request):
    print(request.method, request.url.path, file=sys.stderr)
    if request.method == "POST":
        return httpx.Response(201, json={"id": 7, "native_meeting_id": "n-7"})
    return httpx.Response(200, json={"status": "completed", "segments": segments})
Client = httpx.AsyncClient
httpx.AsyncClient = lambda **kw: Client(transport=httpx.MockTransport(answer), **kw)
client, sys.argv = sys.argv[2], sys.argv[2:]
runpy.run_path(client, run_name="__main__")
"""


async def refuses_after_one_frame(ws):
    await ws.send(json.dumps({"type": "ready", "max_duration_sec": 1800, "received_sec": 0.0}))
    await ws.recv()
    await ws.send(json.dumps({"type": "error", "error": "rate_limited"}))
    await ws.close(code=4429)


async def never_ends(ws):
    await ws.send(json.dumps({"type": "ready", "max_duration_sec": 1800, "received_sec": 0.0}))
    async for msg in ws:
        if isinstance(msg, str) and json.loads(msg).get("type") == "stop":
            await ws.wait_closed()


async def stops(ws):
    await ws.send(json.dumps({"type": "ready", "max_duration_sec": 1800, "received_sec": 0.0}))
    async for msg in ws:
        if isinstance(msg, str) and json.loads(msg).get("type") == "stop":
            await ws.send(json.dumps({"type": "stopped", "received_sec": 1.0}))
            await ws.close(code=1000)


async def case(handler, segments: list[dict], wav: str) -> tuple[int | None, dict | None, str]:
    """client.py's exit code (None when it did not end in 20 s), its report and its stderr."""
    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", WRAPPER, json.dumps(segments), CLIENT, "--gateway", f"http://127.0.0.1:{port}",
            "--wav", wav, "--speed", "100", "--wait", "2",
            env={**os.environ, "E2E_API_KEY": "test-key"},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), 20)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return None, None, "did not end"
    try:
        report = json.loads(out)
    except ValueError:
        report = None
    return proc.returncode, report, err.decode()


async def main() -> int:
    wav = os.path.join(tempfile.mkdtemp(), "one-second.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    said = [{"text": "hello there", "start": 0.0, "end": 1.0}]
    failed = 0

    def check(name: str, cond: bool, detail: object) -> None:
        nonlocal failed
        print(f"  {'✅' if cond else '❌'} {name}" + ("" if cond else f"  — {detail}"))
        failed += not cond

    rc, report, err = await case(refuses_after_one_frame, said, wav)
    check("a refusal in the stream exits 1 and reports the server's word",
          rc == 1 and (report or {}).get("stream_error") == "rate_limited", (rc, report, err))
    check("after a refusal the transcript is not waited for", "GET /transcripts" not in err, err[-300:])
    rc, report, err = await case(never_ends, said, wav)
    check("a server that neither stops nor closes is waited for --wait, then exits 1",
          rc == 1 and "no stopped" in str((report or {}).get("stream_error")), (rc, report, err))
    rc, report, err = await case(stops, [], wav)
    check("a completed note with no transcript exits 1", rc == 1 and report and report["segments"] == 0, (rc, report, err))
    rc, report, err = await case(stops, said, wav)
    check("a completed note with a transcript exits 0",
          rc == 0 and report and report.get("ok") and report["text"] == "hello there", (rc, report, err))
    print(f"\n{'❌' if failed else '✅'} voice-note client: {5 - failed} of 5 checks pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
