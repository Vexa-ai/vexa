"""The bank profile's user side, run from a workstation Pod outside the release namespace:

  python3 journey.py meeting                a meeting bot to `active`, with a transcript segment (needs KEY)

Env: GATEWAY (the gateway's URL), KEY (the person's API key). It prints `RESULT <step> PASS|FAIL <detail>` last,
and exits 0 only on PASS. Standard library only.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

G = os.environ.get("GATEWAY", "").rstrip("/")
KEY = os.environ.get("KEY", "")


def call(method, url, data=None, headers=None, timeout=60):
    headers = dict(headers or {})
    body = None if data is None else json.dumps(data).encode()
    if body is not None:
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def result(step, ok, detail):
    print(f"RESULT {step} {'PASS' if ok else 'FAIL'} {detail}")
    sys.exit(0 if ok else 1)


def api(method, path, data=None, timeout=60):
    return call(method, G + path, data, {"X-API-Key": KEY}, timeout)


def meeting():
    native = "bank-%d" % int(time.time())
    code, _, raw = api("POST", "/bots", {"platform": "google_meet", "native_meeting_id": native,
                                         "bot_name": "mock:normal", "transcribe_enabled": False})
    print("POST /bots:", code, raw[:300])
    if code not in (200, 201):
        result("meeting", False, f"POST /bots -> {code} {raw[:300]!r}")
    row, segments, seen = None, [], []
    deadline = time.time() + 240
    while time.time() < deadline:
        code, _, raw = api("GET", "/meetings")
        rows = [m for m in (json.loads(raw or b"{}").get("meetings") or [])
                if m.get("native_meeting_id") == native] if code == 200 else []
        row = rows[0] if rows else None
        if row and row.get("status") not in seen:
            seen.append(row.get("status"))
        code, _, raw = api("GET", f"/transcripts/google_meet/{native}")
        if code == 200:
            segments = json.loads(raw or b"{}").get("segments") or []
        if row and row.get("status") in ("completed", "failed") and segments:
            break
        time.sleep(1)
    trail = [t.get("to") for t in ((row or {}).get("data") or {}).get("status_transition") or []]
    print("row:", json.dumps(row)[:800])
    print("segments:", json.dumps(segments)[:600])
    ok = "active" in trail + seen and len(segments) >= 1 and (row or {}).get("status") == "completed"
    result("meeting", ok, f"statuses polled {seen}; trail {trail}; {len(segments)} segment(s); "
                          f"first {segments[0].get('text') if segments else None!r}")


if __name__ == "__main__":
    {"meeting": meeting}[sys.argv[1]]()
