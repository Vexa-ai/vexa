"""The signed calls to the credential broker, and the door records a person's use of a connection leaves."""

import base64
import json
import os
import re
import urllib.error
import urllib.request
import hashlib
import uuid

from core.api import ports
from core.api.connections import needs_above
from core.api.connections import declared_accounts
from core.api.connections import grants
from core.api.language import check
from core.api.language import clock
from core.api.records import keys
from core.api.records import nodes

NS = uuid.UUID("0b2c6a1e-5d47-5f3a-9e1c-7a4d2b8c9e10")


# ---- the broker (broker.v1) --------------------------------------------------------------------------------------------
KEYS: dict = {}   # key file -> the loaded key: each file is read and parsed once in a process


def _signing_key(pq=False):
    from cryptography.hazmat.primitives import serialization
    p = os.environ.get("BRAIN_BROKER_SIGNING_KEY" + ("_PQ" if pq else ""))
    if not p: return None
    if p not in KEYS:
        with open(p, "rb") as f: KEYS[p] = serialization.load_pem_private_key(f.read(), None)
    return KEYS[p]


class NoBroker(Exception):
    pass


def signed(path, body):
    """a broker.v1 POST (/request, /stream or /bytes): the exact body bytes signed with the core's broker.v1 key -> urllib Request.
    NoBroker when no broker or no key is configured"""
    url = os.environ.get("BRAIN_BROKER_URL")
    if not url: raise NoBroker("no broker is configured")
    from cryptography.exceptions import UnsupportedAlgorithm
    try: key, pq = _signing_key(), _signing_key(True)
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm): key = pq = None   # a missing, unreadable, malformed or unknown key: refused, never a crash
    pq_ok = pq is None
    if not pq_ok:                                         # ML-DSA-65 is imported only when that key is set
        try: from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey; pq_ok = isinstance(pq, MLDSA65PrivateKey)
        except ImportError: pass                          # a cryptography build without it can use no such key
    if key is None or not pq_ok: raise NoBroker("the core has no broker signing key")
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    sig = base64.urlsafe_b64encode(key.sign(raw)).rstrip(b"=").decode()
    h = {"Content-Type": "application/json", "Brain-Signature": "ed25519=" + sig}
    if pq is not None: h["Brain-Signature-PQ"] = "mldsa65=" + base64.urlsafe_b64encode(pq.sign(raw, b"brain/request/v2")).rstrip(b"=").decode()
    return urllib.request.Request(url.rstrip("/") + path, data=raw, method="POST", headers=h)


def broker_call(req):
    """POST /request, signed; -> a broker.v1 answer (a malformed or missing answer is failed, never ok)"""
    try: r = signed("/request", req)
    except NoBroker as e: return {"v": 1, "request_id": req["request_id"], "status": "refused", "reason": str(e)}
    needs_above.state.bump("requests")
    try:
        with ports.wired().broker.open(r, timeout=20) as h:
            raw_ans = h.read((1 << 20) + 4096)
            if len(raw_ans) > (1 << 20) + 4095: raise ValueError("answer over 1 MiB")
            ans = json.loads(raw_ans)
    except urllib.error.HTTPError as e:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker answered %d" % e.code}
    except Exception as e:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}
    if not isinstance(ans, dict) or check.check_answer(ans) or ans.get("request_id") != req["request_id"]:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker's answer is not broker.v1"}
    return ans


class ModelRefused(Exception):
    """the broker will not make this model call as asked: one word of its fixed list"""


def model_call(person, connection, args):
    """One metered call of the model a person connected (inference.v1, call `agent`), signed as the core -> the model's answer with its
    usage. ModelRefused with the broker's word; NoBroker when none is configured; anything else is a failure to be read as one."""
    r = signed("/own", {"v": 1, "own": "inference", "as": person, "groups": [], "sent_at": clock.now_text(), "nonce": uuid.uuid4().hex,
                        "record": connection, "call": "agent", "args": args})
    needs_above.state.bump("requests")
    try:
        with ports.wired().broker.open(r, timeout=130) as h: got = json.loads(h.read(1 << 20))
    except urllib.error.HTTPError as e:
        if e.code not in (404, 409): raise ValueError("the broker answered %d" % e.code) from None
        try: word = json.loads(e.read(4096)).get("reason")
        except (ValueError, AttributeError, RecursionError): word = None
        raise ModelRefused(word if isinstance(word, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", word) else "refused") from None
    if not isinstance(got, dict) or got.get("status") != "ok": raise ValueError("the broker's answer is not inference.v1")
    return got["answer"]


# ---- the connections door's own request and stream call (broker.v1: no run_as, no cause) ----------
def account_group_of(person):
    """a Person's own account group: the node at their own key account-group:<person> (sign-in makes it, as the Person)"""
    return keys.key_id(person, declared_accounts.ACCOUNT_GROUP + person)


def in_key_space(node, group, key):
    """node is the node at key in group's key space (core_space_key_id): the connections door's check that a Collection is an
    account group's own. The door builds no key itself; this file holds the derivations."""
    try: return str(node) == keys.space_key_id(group, key)
    except (ValueError, TypeError): return False


def door_grant(person, connection, automation, broker, call=None):
    """the owner's Grant on the connection, the one sign-in writes (grant:<connection>:<automation> in the owner's key space), read as
    the operator and checked as the worker checks it (grant_problem) -> (grant id, None) or (None, why)"""
    op = keys.OPERATOR
    gid = grants.grant_of(person, connection, automation); g = nodes.node_or_none(op, gid, ["grant"])
    why = grants.grant_problem(g, (g or {}).get("facts", []), person, connection, automation, broker, call)
    return (None, why) if why else (gid, None)


class DoorRefusal(dict):
    """an answer the connections door gives itself, never one passed on from upstream: it reads as the plain answer it holds"""


def not_granted(why, call, connection=None, automation=None):
    """the door's refusal when door_grant found no good Grant -> (http status, answer), a DoorRefusal: 403
    not_covered, naming the call, when the person's Grant is good, its calls leave this one out, and no declaration on it names the call
    either, so connecting again would not help; else 409 "connect first", which a new consent repairs."""
    if call is not None and why == grants.NOT_COVERED % call and not grants.declared_covers(connection, automation, call):
        return 403, DoorRefusal(status="refused", reason="not_covered: this connection does not allow %s" % call)
    return 409, DoorRefusal(status="refused", reason="connect first")


def door_request(person, connection, call, args, automation, broker, press=None, by=None, relay=False):
    """one broker.v1 request from the connections door, `as` the owner under their Grant, no run_as and no cause -> (http status,
    answer). No Grant `active`: 409 "connect first", nothing sent (not_granted). The answer the broker gives is passed back as it is (broker.v1).
    press (with by, the signed-in caller): the caller's id for one press. The request_id is derived from them, so the same press sent twice
    (any hop re-sending a POST) with the same connection, call and args is one call: the second is answered with the first's kept answer (request_id, by the contract).
    relay: the owner's relay door: the broker answers and keeps no copy, and only for a call its pin lists as a relay."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return not_granted(why, call, connection, automation)
    said = json.dumps([connection, call, args], sort_keys=True, separators=(",", ":"))   # one press is one call: the same id with another call is another request
    rid = str(uuid.uuid5(NS, "door-press|%s|%s|%s|%s" % (by or person, person, press, hashlib.sha256(said.encode()).hexdigest()))) if press else str(uuid.uuid4())
    req = {"v": 1, "request_id": rid, "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
           "sent_at": clock.now_text()}
    if relay: req["relay"] = True
    if check.check("broker.schema.json#/$defs/request", req): return 400, {"status": "refused", "reason": "not a broker.v1 request"}
    ans = broker_call(req)
    st = {"ok": 200, "refused": 409, "failed": 503}.get(ans.get("status"), 502)   # failed: it may work later, not a bad gateway
    return st, {k: ans[k] for k in ("status", "reason", "answer", "retry_after") if k in ans}


def door_stream(person, connection, call, args, automation, broker, after=None):
    """one broker.v1 stream call from the connections door -> (200, the open response: application/x-ndjson lines {mark, line}) or
    (status, why). No Grant `active`: 409 "connect first", nothing sent."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return not_granted(why, call, connection, automation)
    body = {"v": 1, "stream_id": str(uuid.uuid4()), "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
            "sent_at": clock.now_text()}
    if isinstance(after, int) and not isinstance(after, bool) and after >= 0: body["after"] = after
    if check.check("broker.schema.json#/$defs/stream", body): return 400, {"status": "refused", "reason": "not a broker.v1 stream call"}
    try: r = signed("/stream", body)
    except NoBroker as e: return 409, {"status": "refused", "reason": str(e)}
    try: return 200, ports.wired().broker.open(r, timeout=60)
    except urllib.error.HTTPError as e:
        try: a = json.loads(e.read(4096) or b"{}")
        except ValueError: a = {}
        return (409 if e.code == 409 else 502), {"status": a.get("status") or "failed", "reason": str(a.get("reason") or "the broker answered %d" % e.code)[:200]}
    except Exception as e: return 502, {"status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}


def door_bytes(person, connection, call, args, rng, automation, broker):
    """one bytes call from the connections door -> (200, the open response: its status and headers, the bytes as
    they arrive) or (status, why). No Grant `active`: 409 "connect first", nothing sent."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return not_granted(why, call, connection, automation)
    body = {"v": 1, "bytes_id": str(uuid.uuid4()), "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
            "sent_at": clock.now_text()}
    if rng: body["range"] = rng
    if check.check("broker.schema.json#/$defs/bytes", body): return 400, {"status": "refused", "reason": "not a broker.v1 bytes call"}
    try: r = signed("/bytes", body)
    except NoBroker as e: return 409, {"status": "refused", "reason": str(e)}
    try: return 200, ports.wired().broker.open(r, timeout=30)
    except urllib.error.HTTPError as e:
        try: a = json.loads(e.read(4096) or b"{}")
        except ValueError: a = {}
        return (409 if e.code == 409 else 503 if e.code == 503 else 502), {"status": a.get("status") or "failed", "reason": str(a.get("reason") or "the broker answered %d" % e.code)[:200]}
    except Exception as e: return 502, {"status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}
