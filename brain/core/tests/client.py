"""A small HTTP client for the API, shared by its tests and by the script that fills a stand. Not code of the core."""

import json
import os
import sys
import urllib.error
import urllib.request

from core.api.records.keys import fid   # noqa: F401  asked of this file by the scripts
from core.api.request import caller_tokens

API = os.environ.get("BRAIN_API", "http://127.0.0.1:18640")
_KEY = None


def key():
    global _KEY
    if _KEY is None: _KEY = caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"])
    return _KEY


def token(sub, seconds=3600):
    pq = os.environ.get("BRAIN_SIGNER_KEY_PQ")           # set: v2 bearers (the API must run BRAIN_PQ_MODE accept or require)
    return caller_tokens.mint(key(), caller_tokens.load_key(pq) if pq else None, sub, seconds)


def call(method, path, body=None, tok=None, raw=False, headers=None):
    """-> (status, parsed JSON or text)"""
    h = dict(headers or {})
    if tok: h["Authorization"] = "Bearer " + tok
    data = None
    if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=45) as r: st, b, ct = r.status, r.read(), r.headers.get("Content-Type", "")  # nosec B310: API is the http(s) base the operator sets
    except urllib.error.HTTPError as e: st, b, ct = e.code, e.read(), e.headers.get("Content-Type", "")
    if raw or not ct.startswith("application/json"): return st, b.decode(errors="replace")
    return st, json.loads(b or b"null")


class Checks:
    def __init__(s): s.rows = []
    def add(s, name, ok, detail=""):
        s.rows.append((name, bool(ok))); print(("ok   " if ok else "FAIL ") + name + (("  · " + str(detail)[:160]) if detail and not ok else ""), flush=True)
    def done(s, title):
        n = sum(1 for _, o in s.rows if o); print("%s %d/%d" % (title, n, len(s.rows)), flush=True)
        sys.exit(0 if n == len(s.rows) else 1)
