#!/usr/bin/env python3
"""link_tail.py — follow the person's stream of calls (`GET /link/events`) and record it as JSONL.

usage: VEXA_API_KEY=<key> link_tail.py <gateway_url> <seconds> <out_file>   follow it; journey.sh starts
                                                                     this before the spawn
       NATIVE=<native_id> link_tail.py --read <out_file>             say whether that meeting was in it:
                                                                     "ok …" or what is missing

One line per answer (`{"status": 200}`) and one per event. Standard library only.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def follow(gateway: str, api_key: str, seconds: float, out_file: str) -> None:
    cursor, deadline = "", time.time() + seconds
    with open(out_file, "w") as out:
        def write(line: dict) -> None:
            out.write(json.dumps(line) + "\n")
            out.flush()
        while time.time() < deadline:
            query = urllib.parse.urlencode({"cursor": cursor, "timeout_sec": 5})
            request = urllib.request.Request(f"{gateway.rstrip('/')}/link/events?{query}", headers={"X-API-Key": api_key})
            try:
                with urllib.request.urlopen(request, timeout=30) as answer:
                    status, lines = answer.status, answer.read().decode().splitlines()
            except urllib.error.HTTPError as e:
                status, lines = e.code, []
            except Exception as e:  # noqa: BLE001  a dropped or cut answer is recorded, and the stream is followed on
                status, lines = type(e).__name__, []
            write({"status": status})
            if status != 200:
                time.sleep(2)
            for line in lines:
                if line.startswith("cursor "):
                    cursor = line[len("cursor "):]
                elif line.strip():
                    try:
                        write(json.loads(line))
                    except ValueError:
                        write({"unreadable": line[:200]})


def read(out_file: str, native_id: str) -> str:
    try:
        lines = [json.loads(line) for line in open(out_file)]
    except OSError:
        lines = []
    answers = [line["status"] for line in lines if set(line) == {"status"}]
    refused = sorted({str(a) for a in answers if a != 200})
    ours = [line for line in lines if (line.get("meeting") or {}).get("native_id") == native_id]
    seen = f"{len(answers)} answer(s), {len(ours)} event(s) of {native_id}"
    states = [line["status"] for line in ours if line.get("event") == "status"]
    if not answers or refused or not states:
        return f"missing: {seen}; not 200: {', '.join(refused) or 'none'}; states: {', '.join(states) or 'none'}"
    return f"ok {seen}; states: {', '.join(states)}"


if __name__ == "__main__":
    if sys.argv[1] == "--read":
        print(read(sys.argv[2], os.environ["NATIVE"]))
    else:
        follow(sys.argv[1], os.environ["VEXA_API_KEY"], float(sys.argv[2]), sys.argv[3])
