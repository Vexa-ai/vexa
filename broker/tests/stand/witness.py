"""STAND ONLY: drive a REAL brain broker process (the
image built from this branch, `vexa_broker.main:app`, every setting from env) against the
fakes (tests/stand/fakes.py): four Grant consents, reads and a draft through broker.v1 POST /request,
a revoke ended by the follower, the recording of everything that left for "Google", and every
deleted send or hand-out route missing, the owned routes answering, and the boot refusing a missing
route list or an unowned send route. Prints one JSON line per check and a summary; exit 1 on any failed check.
"""
import base64, datetime, json, os, sys, time, urllib.error, urllib.request, uuid

sys.path.insert(0, "/app")
from vexa_broker.door import assertion  # noqa: E402

DIR = sys.argv[1]
BROKER = "http://127.0.0.1:8100"
CORE = "http://127.0.0.1:8000"
G = json.load(open(os.path.join(DIR, "grants.json")))
NAMES = json.load(open(os.path.join(DIR, "names.json")))          # {name: gid}
PERSON = NAMES["person"]
HUMAN = open(os.path.join(DIR, "keys", "human.key"), "rb").read().strip()
from cryptography.hazmat.primitives import serialization  # noqa: E402
CORE_KEY = serialization.load_pem_private_key(open(os.path.join(DIR, "core.key"), "rb").read(), None)
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(ok)
    print(json.dumps({"check": name, "ok": bool(ok), "detail": detail}))


def http(method, url, body=b"", headers=None):
    req = urllib.request.Request(url, data=body if method != "GET" else None, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def human(method, path, body=None, session="stand-session"):
    raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
    h = assertion.sign(HUMAN, role="human", actor=PERSON, session=session, method=method, path=path, body=raw)
    return http(method, BROKER + path, raw, {assertion.HEADER: h, "Content-Type": "application/json"})


def request(call, args, gid, connection, run_as):
    req = {"v": 1, "request_id": str(uuid.uuid4()), "connection": connection, "call": call, "args": args,
           "as": PERSON, "grant": gid, "run_as": run_as,
           "cause": {"automation": run_as, "rev": 1, "item": str(uuid.uuid4()), "depth": 1},
           "sent_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    raw = json.dumps(req, separators=(",", ":"), sort_keys=True).encode()
    sig = base64.urlsafe_b64encode(CORE_KEY.sign(raw)).rstrip(b"=").decode()
    return http("POST", BROKER + "/request", raw, {"Brain-Signature": "ed25519=" + sig, "Content-Type": "application/json"})


def connect(name, scope, account, expires_in=3600):
    gid = NAMES[name]
    code = "code-" + name
    http("POST", CORE + "/stand/scope", json.dumps({"code": code, "scope": scope, "account": account,
                                                    "expires_in": expires_in}).encode())
    st, a = human("POST", f"/api/broker-grants/{gid}/authorize", {})
    if st != 200:
        return st, a
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(a["authorize_url"]).query)
    state = q["state"][0]
    return human("GET", "/api/auth/callback/google?" + urllib.parse.urlencode({"state": state, "code": code}))


def facts(gid):
    return http("POST", CORE + "/stand/facts")[1].get(gid, [])


import urllib.parse  # noqa: E402


import sqlite3  # noqa: E402

READ = "https://www.googleapis.com/auth/gmail.readonly"
COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
INFO, OWNER = "info@example.test", "owner@example.test"
BID = os.environ["STAND_BROKER_ID"]


def record():
    return [json.loads(x) for x in open(os.path.join(DIR, "gmail-record.jsonl"))]


def active_by_broker(name):
    return any(f["body"].get("state") == "active" and f["by"] == BID for f in facts(NAMES[name]))


def kept_credential(name):
    with sqlite3.connect(os.path.join(DIR, "state", "secrets.sqlite")) as c:
        return c.execute("SELECT COUNT(*) FROM secret_versions WHERE path=?", ("gmail-grant-" + NAMES[name],)).fetchone()[0] > 0


def run_as(name):
    return G[NAMES[name]]["body"]["automation"]


def ask(call, args, name, connection):
    return request(call, args, NAMES[name], connection, run_as(name))[1]


# 1. consents
st, a = connect("info_reader", READ, INFO)
check("connect info reader (exact scope, right mailbox)", st == 200 and a.get("status") == "connected"
      and active_by_broker("info_reader") and kept_credential("info_reader"), st)
st, a = connect("info_superset", READ + " " + COMPOSE, INFO)
check("a reader consent carrying compose connects nothing, refused for its scope, token never used",
      st == 409 and a.get("reason") == "consent_scope_not_exact" and not facts(NAMES["info_superset"])
      and not kept_credential("info_superset")
      and not any(r.get("code") == "code-info_superset" and r["method"] == "GET" for r in record()), a)
st, a = connect("info_wrong_account", READ, OWNER)
check("a consent from the wrong mailbox connects nothing (account_mismatch)",
      st == 409 and a.get("reason") == "account_mismatch" and not facts(NAMES["info_wrong_account"])
      and not kept_credential("info_wrong_account"), a)
for name, scope, acct, exp in (("info_drafter", COMPOSE, INFO, 3600), ("owner_reader", READ, OWNER, 3600),
                               ("owner_drafter", COMPOSE, OWNER, 1)):
    st, a = connect(name, scope, acct, exp)
    check("connect " + name, st == 200 and a.get("status") == "connected" and active_by_broker(name), st)

# 2. reads and drafts through broker.v1 /request; the fake enforces scope and mailbox per token
a = ask("gmail.history.list", {"startHistoryId": "100"}, "info_reader", "gmail-info")
check("history.list ok", a.get("status") == "ok" and a["answer"]["message_ids"] == ["m1"], a.get("reason"))
a = ask("gmail.messages.get", {"id": "m1"}, "info_reader", "gmail-info")
check("info@ message read with the info reader's own token, auth pass", a.get("status") == "ok"
      and a["answer"]["auth"] == "pass" and record()[-1].get("code") == "code-info_reader", a.get("reason"))
a = ask("gmail.messages.get", {"id": "m2"}, "owner_reader", "gmail-operator")
check("owner@ message read with the owner reader's own token (the fake serves m2 to owner@ only)",
      a.get("status") == "ok" and a["answer"]["mailbox"] == OWNER and record()[-1].get("code") == "code-owner_reader",
      a.get("reason"))
a = ask("gmail.messages.get", {"id": "m1"}, "owner_reader", "gmail-info")
check("the owner Grant never reads info@", a.get("status") == "refused" and a["reason"] == "grant_mismatch", a.get("reason"))
a = ask("gmail.drafts.create", {"to": "customer@example.test", "subject": "Re", "body": "Thanks"}, "info_drafter", "gmail-info")
check("info@ draft with the drafter's own compose token, sent false", a.get("status") == "ok" and a["answer"]["sent"] is False
      and record()[-1].get("code") == "code-info_drafter", a.get("reason"))
a = ask("gmail.drafts.create", {"to": "customer@example.test", "body": "x"}, "info_reader", "gmail-info")
check("the reader Grant cannot draft", a.get("status") == "refused" and a["reason"] == "grant_call", a.get("reason"))
time.sleep(2)
n0 = len(facts(NAMES["owner_drafter"]))
a = ask("gmail.drafts.create", {"to": "customer@example.test", "body": "x"}, "owner_drafter", "gmail-operator")
check("a lapsed token is refreshed; Google's invalid_grant ends the Grant expired",
      a.get("status") == "refused" and a["reason"] == "grant_expired" and not kept_credential("owner_drafter")
      and facts(NAMES["owner_drafter"])[0]["body"].get("state") == "expired" and len(facts(NAMES["owner_drafter"])) == n0 + 1,
      a.get("reason"))

# 3. every deleted send or hand-out route is missing from the broker itself, signed as every role
#    it holds (404, the framework's own), in every method and with a trailing slash; unsigned, and as
#    a role whose key it no longer reads, 401. A route the deployment `own` has answers everybody with
#    one 404 that names its setting. Owned routes still answer.
import hashlib, hmac  # noqa: E402
from vexa_broker.door import identity_token  # noqa: E402
KEYS = {r: open(os.path.join(DIR, "keys", r + ".key"), "rb").read().strip() for r in
        ("agent", "human", "sensors", "git", "bots", "signals")}
GW = serialization.load_pem_private_key(open(os.path.join(DIR, "gateway.key"), "rb").read(), None)
CID = "a" * 32
DELETED = [("POST", "/api/internal/mail/smtp-credential"), ("POST", "/api/connections/{cid}/call"),
           ("POST", "/api/connections/{cid}/custom-secret"), ("POST", "/api/connections/{cid}/oauth-application"),
           ("POST", "/api/connections/{cid}/prepare"), ("POST", "/api/connections/{cid}/request"),
           ("POST", "/api/connections/{cid}/read"), ("POST", "/api/connections/{cid}/draft"),
           ("POST", "/api/connections/{cid}/draft-update"), ("POST", "/api/connections/{cid}/calendar-event"),
           ("GET", "/api/preferences"), ("POST", "/api/preferences"), ("POST", "/api/internal/git-secret"),
           ("POST", "/api/internal/bot-account"), ("POST", "/api/internal/signals/model-key")]


def as_role(role, method, path, body=None, signed_by=None):
    raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
    h = {"Content-Type": "application/json"}
    if role:
        h[assertion.HEADER] = assertion.sign(KEYS[signed_by or role], role=role, actor=PERSON, session="stand-session",
                                             method=method, path=path, body=raw)
    if role == "agent":
        h[identity_token.HEADER] = identity_token.sign(GW, {"sub": PERSON, "scopes": ["bot", "tx"]})
    req = urllib.request.Request(BROKER + path, data=raw if method not in ("GET", "HEAD") else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


NOT_OWN = ("/api/internal/bot-account", "/api/internal/signals/model-key")      # bot accounts: this broker's own door, without its key


def named(m, spelled, path):
    """Whether this very call is one that is told the setting."""
    return path not in NOT_OWN and spelled == path.replace("{cid}", CID) and (m, path) in DELETED


wrong = []
for method, path in DELETED:
    p = path.replace("{cid}", CID)
    for spelled in (p, p + "/"):
        for role in ("agent", "human", "sensors"):           # an assertion signs GET and POST only
            for m in ("GET", "POST"):
                st, body = as_role(role, m, spelled, {} if m == "POST" else None)
                told = json.loads(body or b"{}")
                if st != 404 or (told.get("reason") != "route_not_served" if named(m, spelled, path) else told.get("detail") != "Not Found"):
                    wrong.append((role, m, spelled, st))
        for m in ("GET", "POST", "PUT", "OPTIONS", "HEAD", "DELETE", "PATCH"):
            st, _ = as_role(None, m, spelled)
            if st != (404 if named(m, spelled, path) else 401):
                wrong.append((None, m, spelled, st))
    for role in ("git", "bots", "signals"):
        st, _ = as_role(role, method, p, {} if method == "POST" else None)
        if st != (404 if named(method, p, path) else 401):
            wrong.append((role, method, p, st))
check("all %d deleted routes answer 404 to agent, human and sensors (GET and POST, 2 spellings); 401, or the 404 that names "
      "`own`, unsigned in 7 methods and to the git, bots and signals roles" % len(DELETED), not wrong, wrong[:5])

st, b = as_role("human", "GET", "/api/connections")
check("owned: the person lists connections", st == 200 and "connections" in json.loads(b), st)
st, b = as_role("human", "POST", "/api/setup", {"provider": "google_calendar", "label": "Work"})
cal = json.loads(b).get("connection_id", "")
check("owned: a calendar setup", st == 200 and len(cal) == 32, st)
st, b = as_role("human", "POST", "/api/setup", {"provider": "custom_secret", "label": "Bot"})
check("a custom-service setup is refused", st == 409, st)
st, b = as_role("human", "POST", "/api/connections/%s/authorize" % cal, {})
url = json.loads(b).get("authorize_url", "")
check("owned: the calendar consent starts read-only, no extra grant",
      st == 200 and "calendar.events.readonly" in url and "include_granted_scopes" not in url and "gmail" not in url, st)
st, b = as_role("human", "POST", "/api/connections/%s/authorize" % cal, {"grant": "calendar_write"})
check("the calendar write grant is refused", st == 409, st)
st, b = as_role("human", "GET", "/api/sensor-grants")
check("owned: the person lists sensor grants", st == 200, st)
st, b = as_role("human", "POST", "/api/hooks", {"label": "stand", "scheme": "vexa"})
hook = json.loads(b)
check("owned: a hook is made and its secret answered once to its maker", st == 200 and len(hook.get("secret", "")) == 64, st)
event = json.dumps({"event_id": "evt_stand", "event_type": "meeting.completed"}).encode()
ts = str(int(time.time()))
sig = "sha256=" + hmac.new(hook["secret"].encode(), ts.encode() + b"." + event, hashlib.sha256).hexdigest()
st, _ = http("POST", BROKER + hook["path"], event, {"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts,
                                                    "Content-Type": "application/json"})
check("owned: a signed sender's post to the hook is accepted", st in (200, 202), st)
st, b = as_role("sensors", "POST", "/api/internal/sensor/hook-events", {"owner": PERSON, "hook_id": hook["hook_id"]})
check("owned: the sensor reads the hook's event", st == 200 and "evt_stand" in b.decode(), st)
st, _ = as_role("human", "POST", "/api/hooks/%s/revoke" % hook["hook_id"])
check("owned: the person revokes the hook", st == 200, st)
del hook, sig

# 4. revoke both readers: refused at once, ended by the follower within a minute, the others untouched
log_at = os.path.getsize(os.path.join(DIR, "broker.log"))
t0 = time.time()
for name in ("info_reader", "owner_reader"):
    http("POST", CORE + "/stand/revoke/" + NAMES[name])
a = ask("gmail.history.list", {"startHistoryId": "100"}, "info_reader", "gmail-info")
check("a revoked Grant is refused at once by /request", a.get("status") == "refused" and a["reason"] == "grant_inactive", a.get("reason"))
gone = False
while time.time() - t0 < 75:
    if not kept_credential("info_reader") and not kept_credential("owner_reader"):
        gone = True
        break
    time.sleep(2)
tail = open(os.path.join(DIR, "broker.log")).read()[log_at:]
revoked_tokens = {r["token"] for r in record() if r["path"] == "/revoked-token" and r["t"] >= t0}
check("the follower ended both revoked Grants within 75 s: credentials deleted, their tokens revoked at Google",
      gone and tail.count('"reason":"revoked"') + tail.count('"reason": "revoked"') >= 2
      and {"stand-refresh-code-info_reader", "stand-refresh-code-owner_reader"} <= revoked_tokens, round(time.time() - t0, 1))
a = ask("gmail.drafts.create", {"to": "customer@example.test", "body": "still here"}, "info_drafter", "gmail-info")
check("the info drafter still works after the readers' revoke", a.get("status") == "ok", a.get("reason"))

# 5. what left for "Google"
rows = [r for r in record() if r["path"] != "/revoked-token"]
bad = [r for r in rows if r["path"].rstrip("/").split("/")[-1] in ("send", "import", "insert") or "/settings" in r["path"]
       or ":send" in r["path"]]
posts = sorted({r["path"] for r in rows if r["method"] == "POST"})
check("nothing that left for Google was a send, import, insert or settings call", not bad, len(rows))
check("the only POSTs were token, revoke and drafts", posts == ["/gmail/v1/users/me/drafts", "/revoke", "/token"], posts)
check("every drafts POST used a compose token, every mail read a readonly token",
      all((r.get("code") or "").endswith("drafter") for r in rows if r["path"].endswith("/drafts"))
      and all((r.get("code") or "").endswith("reader") for r in rows if "/messages" in r["path"] or "/history" in r["path"]))

# 6. the boot refuses without the route list, and a broker whose list leaves a send route unowned
#    never starts (the same code as the image, run here with the stand's env)
import shutil, subprocess  # noqa: E402
env = {k: v for k, v in os.environ.items() if k != "VEXA_CONNECTIONS_ROUTES"}
probe = ("import sys; from vexa_broker import main; from vexa_broker.config_preflight import ConfigError\n"
         "try:\n main.build_app()\nexcept ConfigError as e:\n print(e); sys.exit(7)\nsys.exit(0)")
r = subprocess.run([sys.executable, "-c", probe], env={**env, "PYTHONPATH": "/app",
                   "VEXA_CONNECTIONS_STATE_DIR": DIR + "/probe1"}, capture_output=True, text=True)
check("the boot refuses without VEXA_CONNECTIONS_ROUTES", r.returncode == 7 and "VEXA_CONNECTIONS_ROUTES" in r.stdout,
      r.stdout.strip()[-160:] or r.stderr.strip()[-160:])
tampered = os.path.join(DIR, "tampered")
shutil.rmtree(tampered, ignore_errors=True)
shutil.copytree("/app/vexa_broker", os.path.join(tampered, "vexa_broker"))
f = os.path.join(tampered, "vexa_broker", "broker-routes.v1.json")
spec = json.load(open(f))
next(x for x in spec["routes"] if x["path"] == "/request")["owner"] = None
json.dump(spec, open(f, "w"))
r = subprocess.run([sys.executable, "-c", probe], env={**env, "VEXA_CONNECTIONS_ROUTES": "brain", "PYTHONPATH": tampered,
                   "VEXA_CONNECTIONS_STATE_DIR": DIR + "/probe2"}, capture_output=True, text=True)
check("a send route left without an owner stops the boot", r.returncode == 7 and "no owner" in r.stdout,
      r.stdout.strip()[-160:] or r.stderr.strip()[-160:])

print(json.dumps({"summary": "%d/%d" % (sum(RESULTS), len(RESULTS))}))
sys.exit(0 if all(RESULTS) else 1)
