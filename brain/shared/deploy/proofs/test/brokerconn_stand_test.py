"""shared/deploy/proofs/test/brokerconn_stand_test.py · the broker's read of operator:connections against a REAL core
(shared/deploy/proofs/connstandcheck.sh: the runtime image on a fresh postgres, the stand fixture, the seeds loaded through the API).

The broker boots as production will (main.build_app, the brain route profile, the four door settings, VEXA_CONNECTIONS_COLLECTION, NO
VEXA_BROKER_GMAIL_MAILBOXES) under an identity of its own that holds nothing. Then:
  1. without a `see` link from operator:connections to that identity, the broker reads no Connection and the door refuses a call of
     a vouched Connection filed there with `undeclared_connection`: no fallback, nothing else answers it;
  2. the operator adds exactly one `see` grant on operator:connections held by the broker's identity (the landing step; in the
     core a grant is the link holder -> target: src the broker's identity, dst the Collection, kind see); a fresh boot
     reads the Connection, and the same call passes the connection check (it is refused further on, for its missing Grant);
  3. the read-back the landing step runs: the broker's identity holds that one link and nothing else;
  4. the link ended, a fresh boot reads none again.
Runs on the host with the broker's python (broker/ deps + cryptography): BRAIN_API (the stand's brain-api), BRAIN_SIGNER_KEY (stand
tokens), BRAIN_OPERATOR, STAND_DIR (a scratch folder this test owns)."""
import base64, contextlib, io, json, os, sys, uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", "..", "broker"))
from core.tests import client                                                              # noqa: E402
from core.tests.client import Checks, call, token, fid                               # noqa: E402
from core.api.records import keys as _sk; _sk.OPERATOR = os.environ.get("BRAIN_OPERATOR") or _sk.OPERATOR   # the operator this client acts for (brain-api reads it from the database)
from core.api.records.keys import key_id                                               # noqa: E402
from cryptography.hazmat.primitives import serialization                  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from fastapi.testclient import TestClient                                 # noqa: E402

C = Checks()
OP = os.environ.get("BRAIN_OPERATOR") or fid(1)
T = token(OP)
D = os.environ["STAND_DIR"]
BROKER_ID = str(uuid.UUID(int=uuid.uuid4().int & ~(0xF000 << 64) | (0x8000 << 64)))   # the broker's own identity (v8, as identities are)
BT = token(BROKER_ID, 7200)
COLL = key_id(OP, "operator:connections")
FEED = {"kind": "Connection", "name": "stand-feed", "host": "api.example.test", "auth": "person", "key_header": "X-API-Key",
        "grant_days": 365,
        "calls": {"item.get": {"method": "GET", "path": "/items/{item_id}", "args": ["item_id"], "money": False}}}

st, coll = call("GET", "/v1/node/" + COLL, tok=T)
C.add("the seed operator:connections is landed (%s)" % COLL, st == 200, st)
# the broker's identity node, made by itself at its own id (in production it exists already); it holds no link
st, r = call("POST", "/v1/node", {"id": BROKER_ID, "body": {"kind": "Person", "name": "stand broker"}}, tok=BT)
C.add("the broker's identity node exists (made by itself, at its own id)", st in (200, 201), r)
st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "key": "stand:connection:stand-feed", "body": FEED, "as": "n"}]}, tok=T)
conn_id = r["results"][0]["id"] if st == 200 else str(uuid.uuid4())
C.add("the operator writes a Connection node", st == 200, r)
st, r = call("POST", "/v1/link", {"src": conn_id, "dst": COLL, "kind": "in"}, tok=T)
C.add("the Connection is filed in operator:connections", st in (200, 201), r)
st, n = call("GET", "/v1/node/" + conn_id, tok=T)
C.add("the core answers the Connection vouched", st == 200 and n.get("vouched") is True, n)

core_key = Ed25519PrivateKey.generate()            # stands in for the core's request-signing key (the ConfigMap's public key)
open(os.path.join(D, "core.pub"), "wb").write(core_key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
tok_file = os.path.join(D, "core-token")
open(tok_file, "w").write(BT + "\n")
keys = os.path.join(D, "keys"); os.makedirs(keys, exist_ok=True)
for role in ("agent", "human", "sensors", "store"):
    open(os.path.join(keys, role + ".key"), "w").write(os.urandom(32).hex() + "\n")
open(os.path.join(keys, "gateway.pub"), "wb").write(Ed25519PrivateKey.generate().public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def boot(n):
    env = {"VEXA_CONNECTIONS_STATE_DIR": os.path.join(D, "state%d" % n), "VEXA_CONNECTIONS_STORE": "local",
           "VEXA_CONNECTIONS_STORE_KEY_FILE": keys + "/store.key",
           **{"VEXA_CONNECTIONS_%s_KEY_FILE" % r.upper(): "%s/%s.key" % (keys, r) for r in ("agent", "human", "sensors")},
           "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": keys + "/gateway.pub",
           "VEXA_CONNECTIONS_GOOGLE_CLIENT_ID": "stand.apps.googleusercontent.com", "VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET": "stand",
           "VEXA_CONNECTIONS_PRODUCT_REDIRECT": "https://brain.example.test/api/auth/callback/google",
           "VEXA_CONNECTIONS_ROUTES": "brain", "VEXA_CONNECTIONS_COLLECTION": COLL,
           "VEXA_BROKER_CORE_PUBLIC_KEY_FILE": os.path.join(D, "core.pub"), "VEXA_BROKER_IDENTITY": BROKER_ID,
           "VEXA_BROKER_CORE_URL": client.API.rstrip("/"), "VEXA_BROKER_CORE_TOKEN_FILE": tok_file}
    assert "VEXA_BROKER_GMAIL_MAILBOXES" not in env
    from vexa_broker.main import build_app   # noqa: PLC0415
    out = io.StringIO()
    with contextlib.redirect_stdout(out):          # obs.log_event prints one JSON line per event to stdout
        app = build_app(env)
    started = [json.loads(m) for m in out.getvalue().splitlines() if '"event":"broker_started"' in m]
    names = started[-1]["fields"].get("connections") if started else None
    req = {"v": 1, "request_id": str(uuid.uuid4()), "connection": "stand-feed", "call": "item.get", "args": {"item_id": "1"},
           "as": str(uuid.uuid4()), "grant": str(uuid.uuid4()), "run_as": None, "cause": None,
           "sent_at": datetime.now(timezone.utc).isoformat()}
    req = {k: v for k, v in req.items() if v is not None}
    raw = json.dumps(req).encode()
    sig = base64.urlsafe_b64encode(core_key.sign(raw)).rstrip(b"=").decode()
    r = TestClient(app).post("/request", content=raw, headers={"Brain-Signature": "ed25519=" + sig})
    return names, r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text)


def holdings():
    """what the broker's identity holds, as the landing step reads it back: its own node's links and grants (read as itself), and
    every grant on operator:connections whose holder it is (read as the operator; a grant is the link holder -> target)"""
    st, n = call("GET", "/v1/node/%s?links_limit=200" % BROKER_ID, tok=BT)
    st2, c = call("GET", "/v1/node/%s?links_limit=1" % COLL, tok=T)
    if st != 200 or st2 != 200:
        return None
    return {"own_links": n.get("links") or [], "own_grants": n.get("grants") or [],
            "on_connections": [{"kind": g.get("kind"), "until": g.get("until")} for g in (c.get("grants") or [])
                               if g.get("holder") == BROKER_ID]}


before = holdings()
C.add("before the landing: the broker's identity holds no link and no grant on operator:connections (%s)" % before,
      before is not None and before["own_links"] == [] and before["on_connections"] == [], before)


st, w = call("GET", "/v1/walk?node=%s&kind=in&dir=in&lim=10" % COLL, tok=BT)
C.add("without the see link: the core shows the broker nothing of the Collection (walk %s)" % st,
      st == 404 or (st == 200 and not (w.get("results") or [])), {"status": st, "body": w})
names, st, body = boot(1)
C.add("without the see link: the broker reads no Connection (%s)" % names, names == [], names)
C.add("without the see link: the door refuses the call undeclared_connection, no fallback",
      st == 200 and body.get("status") == "refused" and body.get("reason") == "undeclared_connection", body)

st, r = call("POST", "/v1/link", {"src": BROKER_ID, "dst": COLL, "kind": "see"}, tok=T)
C.add("the operator adds one see grant: link broker identity -> operator:connections, kind see", st in (200, 201), r)
names, st, body = boot(2)
C.add("with the see link: the broker reads the Connections filed there (%s)" % names, isinstance(names, list) and "stand-feed" in names,
      names)
C.add("with the see link: the call passes the connection check (refused further on: %s)" % body.get("reason"),
      st == 200 and body.get("reason") != "undeclared_connection", body)
after = holdings()
C.add("read-back: the one new thing the broker's identity holds is the see grant on operator:connections (%s)" % after,
      after is not None and after["on_connections"] == [{"kind": "see", "until": None}]
      and after["own_links"] == before["own_links"] and after["own_grants"] == before["own_grants"], after)
st, r = call("GET", "/v1/node/" + conn_id, tok=BT)
C.add("read-back: the broker can read the Connection only through the Collection (no change grant: can_change false)",
      st == 200 and r.get("can_change") is False, {"status": st, "can_change": r.get("can_change") if isinstance(r, dict) else r})

st, r = call("DELETE", "/v1/link", {"src": BROKER_ID, "dst": COLL, "kind": "see"}, tok=T)
C.add("the operator ends the see link", st == 200, r)
names, st, body = boot(3)
C.add("link ended: a fresh boot reads no Connection again (%s)" % names, names == [], names)
C.add("link ended: the door refuses undeclared_connection again", body.get("reason") == "undeclared_connection", body)
C.done("brokerconn_stand_test")
