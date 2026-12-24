"""Python reads this file at its start when its folder is on PYTHONPATH. It notes every request the installer sends and when each of its
phases ends, and can make each request as slow as a distant server would.

TRACE_TO: the file to append to, one JSON line for each request or phase. TRACE_DELAY_MS: what the way there and back adds to a request;
the installer opens a connection for each one, so that belongs to it.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

TO, DELAY = os.environ.get("TRACE_TO"), float(os.environ.get("TRACE_DELAY_MS", "0")) / 1000
STATEMENT = re.compile(r'sql;desc="([a-z0-9_]+) x([0-9]+)";dur=([0-9.]+)')
lock, watched, begun_writes = threading.Lock(), [], set()


def note(**what):
    with lock, open(TO, "a") as f:
        f.write(json.dumps(what) + "\n")


def watch():
    """For an installer of many requests (pkg/hot.py). Its `combined` calls its own `took(name)` at the end of each phase; the name is read as it is called."""
    hot = sys.modules.get("pkg.hot")
    if watched or not hasattr(hot, "combined"):
        return
    watched.append(True)
    whole = hot.combined.__code__
    took = next((c for c in whole.co_consts if getattr(c, "co_name", "") == "took"), None)
    m = sys.monitoring

    def started(code, _):
        note(phase="read" if code is whole else sys._getframe(1).f_locals["name"], at=time.time())
    m.use_tool_id(m.PROFILER_ID, "trace")
    m.register_callback(m.PROFILER_ID, m.events.PY_START, started)
    for code in filter(None, (whole, took)):
        m.set_local_events(m.PROFILER_ID, code, m.events.PY_START)


def one_request(call):
    """An installer that sends a release as one request (pkg/send) has these phases: it reads, looks at what would change, and writes. What
    follows the look, such as the names it asks for, counts with the look."""
    ends = {"apply, look": "read", "apply, write": "look"}.get(call)
    if ends and ends not in begun_writes:
        begun_writes.add(ends)
        note(phase=ends, at=time.time())


def tool(request):
    try:
        said = json.loads(request.data)
        if request.selector.split("?")[0] == "/v1/apply":
            return "apply, look" if said.get("dry_run") else "apply, write"
        return said["params"]["name"] if said["method"] == "tools/call" else said["method"]
    except (TypeError, ValueError, KeyError):
        return request.selector.split("?")[0]


if TO:
    real = urllib.request.OpenerDirector.open       # urlopen ends here too, and an installer with an opener of its own

    def opened(opener, request, *args, **kw):
        watch()
        if not isinstance(request, urllib.request.Request):
            request = urllib.request.Request(request)
        request.add_header("Prefer", "timing=statements")
        call = tool(request)
        one_request(call)
        begun = time.time()
        time.sleep(DELAY)
        try:
            answer = real(opener, request, *args, **kw)
        except urllib.error.HTTPError as e:
            answer = e
        except OSError as e:   # no answer: refused at the door, cut off, or the installer waited no longer
            note(call=call, at=begun, ms=(time.time() - begun) * 1000, app=0.0, sql={}, status=0, lost=repr(e))
            raise
        timing = answer.headers.get("Server-Timing") or ""
        app = re.search(r"\bapp;dur=([0-9.]+)", timing)
        note(call=call, at=begun, ms=(time.time() - begun) * 1000, app=float(app[1]) if app else 0.0,
             sql={name: [int(times), float(ms)] for name, times, ms in STATEMENT.findall(timing)}, status=answer.status,
             **({"refused": (request.data or b"").decode()[-2000:]} if answer.status >= 400 else {}))
        if isinstance(answer, urllib.error.HTTPError):
            raise answer
        return answer
    urllib.request.OpenerDirector.open = opened
