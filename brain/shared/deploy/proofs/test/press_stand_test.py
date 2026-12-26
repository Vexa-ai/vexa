"""shared/deploy/proofs/test/press_stand_test.py · the server presses (core/api/connections/calls.py "server presses", GET/POST /press/<name>) against
the REAL database, on two brain-api replicas. core/tests/api/connections/test_press.py drives every refusal against a stand-in data
layer; here the two things that stand-in only imitates are the database's own answers:
  * whose target a press reaches: connections.TARGETS (the link table and core_may_see as the presser) and server.holds (change on
    the declared group, or membership, read from the real closure);
  * the keyed write: connections.request_of -> server.write at the presser's own key (core_node_key), so a repeat of one intent
    (the same nonce) inside the window, on either replica or at the same moment on both, is ONE node whose id is the broker
    call's request; another nonce is another node.
Needs the stand shared/deploy/proofs/presscheck.sh builds: BRAIN_API and API2 (two replicas, one database, one session key), BROKER
(shared/deploy/proofs/test/pressbroker.py: verifies each call with the press key, one answer per request id, counts deliveries and what it made),
BRAIN_SIGNER_KEY (stand tokens, for setup only: a press itself never takes a token), and the replicas' own sign-in settings in the
environment (the session cookie is sealed here with the key derived from the same file, as a sign-in would have set it)."""
import http.client, json, os, re, sys, threading, time, urllib.parse, urllib.request, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from core.tests import client
from core.tests.client import Checks, call, token, fid
from core.api.records import keys as _sk; _sk.OPERATOR = os.environ.get("BRAIN_OPERATOR") or _sk.OPERATOR   # the operator this client acts for (brain-api reads it from the database)
from core.api.records.keys import key_id
from core.api.signin import config, sealed_values
from core.api.server import wiring

wiring.wire()

C = Checks()
_add = C.add
def _loud(name, ok, detail=""):
    if not ok and detail: print("  detail: " + json.dumps(detail, default=str)[:3000], flush=True)
    _add(name, ok, detail)
C.add = _loud
OP = os.environ.get("BRAIN_OPERATOR") or fid(1)
T = token(OP)
API1 = os.environ.get("BRAIN_API", "http://127.0.0.1:8080").rstrip("/")
API2 = os.environ["API2"].rstrip("/")
BROKER = os.environ["BROKER"].rstrip("/")
ROLE = os.environ["PRESS_ROLE"]
NONCE = uuid.uuid4().hex[:8]
SC = config.configure(os.environ)          # the replicas' own settings: the same session key file, so the same derived keys
ORIGIN = SC["origin"]
HOSTED = "checkout.example.com"
LINK, WINDOW = 121, 600
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


def keyed(key, b, tok=T):
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "key": key, "body": b, "as": "n"}]}, tok=tok)
    assert st == 200, (key, st, r)
    return r["results"][0]["id"]


def link(src, dst, kind, tok=T): return call("POST", "/v1/link", {"src": src, "dst": dst, "kind": kind}, tok=tok)


def must_link(src, dst, kind, tok=T):
    st, r = link(src, dst, kind, tok)
    assert st in (200, 201, 409), (src, dst, kind, st, r)


def node(nid, tok=T):
    st, n = call("GET", "/v1/node/%s?facts_limit=200" % nid, tok=tok)
    return n if st == 200 else None


def body(n): return json.loads(n["body"]) if isinstance(n["body"], str) else n["body"]


def new_person(name):
    pid = str(uuid.UUID(int=uuid.uuid4().int & ~(0xF000 << 64) | (0x8000 << 64))); tk = token(pid)
    st, r = call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tk)
    assert st in (200, 201), (name, st, r)
    return pid, tk


def cookie(person, mail, sid):
    """the session cookie a sign-in sets for this person (signin/round_trip.py callback): sealed with the replicas' session key"""
    v = sealed_values.seal(SC["k_session"], {"g": SC["gen"], "p": person, "e": mail, "hd": "stand.example", "x": int(time.time()) + 3600, "s": sid, "m": "a"})
    return "%s=%s" % (SC["session_cookie"], v)


def ask(api, method, path, headers=None, form=None):
    """one request, no redirect followed -> (status, headers, parsed JSON or text)"""
    u = urllib.parse.urlsplit(api); c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    h = dict(headers or {}); data = None
    if form is not None: data = urllib.parse.urlencode(form).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        c.request(method, path, body=data, headers=h); r = c.getresponse(); raw = r.read()
        hd = {k.lower(): v for k, v in r.getheaders()}
        if hd.get("content-type", "").startswith("application/json"):
            try: return r.status, hd, json.loads(raw or b"null")
            except ValueError: pass
        return r.status, hd, raw.decode(errors="replace")
    finally: c.close()


LAST = {}                                   # the nonce of the form browser_press last submitted
N1, N2, N3 = "1" * 32, "2" * 32, "3" * 32   # intents this test names itself (a script's fetch gets a fresh one from the door)


def browser_origin(policy): return "null" if (policy or "").strip().lower() == "no-referrer" else ORIGIN


def browser_press(api, name, ck, number=None):
    """as a browser: open the form (a navigation), then submit it. The POST's Origin is what the form's own Referrer-Policy leaves
    a browser to send (no-referrer -> "null"), never injected. -> (the form's answer, the press's answer or None)"""
    q = "?number=%d" % number if number is not None else ""
    g = ask(api, "GET", "/press/%s%s" % (name, q), {"Cookie": ck, "Accept": BROWSER_ACCEPT, "Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"})
    page = g[2] if isinstance(g[2], str) else ""
    tk = re.search(r"<input type=hidden name=token value='([0-9a-f]{64})'>", page); act = re.search(r"<form method=post action='([^']+)'>", page)
    nc = re.search(r"<input type=hidden name=nonce value='([0-9a-f]{32})'>", page)
    if g[0] != 200 or not tk or not act or not nc: return g, None
    LAST["nonce"] = nc.group(1)
    form = {"token": tk.group(1), "nonce": nc.group(1)}
    if number is not None: form["number"] = str(number)
    return g, ask(api, "POST", act.group(1), {"Cookie": ck, "Accept": BROWSER_ACCEPT, "Origin": browser_origin(g[1].get("referrer-policy")),
                                                "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}, form)


def script_fetch(api, ck):
    st, _, o = ask(api, "GET", "/press/go", {"Cookie": ck, "Accept": "application/json", "Sec-Fetch-Site": "same-origin"})
    return o if st == 200 and isinstance(o, dict) else {}


def script_token(api, ck): return script_fetch(api, ck).get("token")


def script_press(api, name, ck, tk, number=None, origin=None, site="same-origin", nonce=N1):
    """as this site's own script: fetch POST, JSON answer"""
    form = {"token": tk, "nonce": nonce}
    if number is not None: form["number"] = str(number)
    return ask(api, "POST", "/press/" + name, {"Cookie": ck, "Accept": "application/json", "Origin": ORIGIN if origin is None else origin,
                                                "Sec-Fetch-Site": site}, form)


def calls():
    with urllib.request.urlopen(BROKER + "/calls", timeout=30) as r: return json.loads(r.read())


def seen_for(target): return [s for s in calls()["seen"] if s["body"].get("target") == target]


# ---- the stand's data, written through the API as production's is ---------------------------------------------------------------
# the declared group (the operator made it and is its member, as the group that books accounts is), three people, and accounts
# the group wrote and linked to their owners. The kinds, the link kind, the role and the hosts are all the declaration's (data).
G = keyed("ps:%s:group" % NONCE, {"kind": "Group", "name": "press stand %s" % NONCE}); must_link(OP, G, "member")
A, AT = new_person("owner a"); B, BT = new_person("owner b"); M, MT = new_person("another signed-in person")
CA, CB, CM = cookie(A, "a@stand.example", "sess-a-" + NONCE), cookie(B, "b@stand.example", "sess-b-" + NONCE), cookie(M, "m@stand.example", "sess-m-" + NONCE)
ACC_A = keyed("ps:%s:holder:a" % NONCE, {"kind": "Holder", "name": "a's"}); ACC_B = keyed("ps:%s:holder:b" % NONCE, {"kind": "Holder", "name": "b's"})
for p_, t_ in ((A, AT), (B, BT)): must_link(OP, p_, "see", tok=t_)        # each owner lets the group's writer see them: a link names two nodes its writer sees
la, lb = link(ACC_A, A, LINK), link(ACC_B, B, LINK)
C.add("setup: the group's writer links each account to its owner (link kind %d)" % LINK, la[0] in (200, 201) and lb[0] in (200, 201), (la, lb))
for who, acc in ((A, ACC_A), (B, ACC_B), (A, ACC_B), (M, ACC_A)):      # owners see their own; A also sees B's and M sees A's (a share):
    must_link(who, acc, "see")                                         # seeing an account is never owning it
ALL = "00000000-0000-0000-0000-000000000001"
DECL = {"role": ROLE, "group": G, "link": LINK, "kind": "Holder", "request": "PressRequest", "key": "press-%s" % NONCE, "target": "target",
        "hosts": [HOSTED], "window": WINDOW, "presses": {
            "go": {"call": "/api/internal/stand/go", "title": "Go", "text": "Continue on the hosted page.", "label": "Continue"},
            "sum": {"call": "/api/internal/stand/sum", "title": "Sum", "text": "Name a number.", "label": "Continue",
                    "number": {"field": "units", "min": 10, "max": 1000}}}}
# step 54: the presses are a declaration (press.server) of a Setup landed on "all" that holds the declared group; each run (a minute apart or more)
# lands a newer version of the same Setup, which replaces the last one's declaration and releases what it held
SU = keyed("ps:%s:setup" % NONCE, {"kind": "Setup", "name": "press-stand", "version": int(time.time() // 60) % 1000000 + 1, "holds": [G]})
DN = keyed("ps:%s:decl" % NONCE, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "press.server", "value": DECL})
must_link(DN, SU, "in")
st, r = link(ALL, SU, 110)
C.add("setup: the operator lands a Setup on «all» that declares the presses (press.server)", st in (200, 201), (st, r))
left = WINDOW - int(time.time()) % WINDOW            # the repeat checks compare presses of ONE window: never start one about to turn
if left < 90: print("waiting %d s for the next window" % (left + 1), flush=True); time.sleep(left + 1)

# ---- 1. declared: both replicas read the declaration from the database -----------------------------------------------------------
# a landing on "all" names "all" to the change listener, so the other replica reads the declarations again within a tick or two
t_end = time.time() + 5
while time.time() < t_end and not all(ask(a, "GET", "/press/go", {"Cookie": CA, "Accept": BROWSER_ACCEPT})[0] == 200 for a in (API1, API2)): time.sleep(0.1)
f1 = ask(API1, "GET", "/press/go", {"Cookie": CA, "Accept": BROWSER_ACCEPT}); f2 = ask(API2, "GET", "/press/go", {"Cookie": CA, "Accept": BROWSER_ACCEPT})
C.add("both replicas serve the declared press form to the signed-in owner", f1[0] == 200 and f2[0] == 200 and "<form method=post action='/press/go'>" in f1[2] + "", (f1[0], f2[0]))
C.add("the form is served with Referrer-Policy same-origin on both", f1[1].get("referrer-policy") == "same-origin" and f2[1].get("referrer-policy") == "same-origin",
      (f1[1].get("referrer-policy"), f2[1].get("referrer-policy")))
C.add("an undeclared name is not a press (the path map answers: no form)", "name=token" not in str(ask(API1, "GET", "/press/nothing", {"Cookie": CA, "Accept": BROWSER_ACCEPT})[2]))
TA1, TA2 = script_token(API1, CA), script_token(API2, CA)
C.add("one sign-in session has one press token on either replica; another person's differs", bool(TA1) and TA1 == TA2 and script_token(API1, CM) not in (None, TA1), (TA1 is None, TA2 is None))
C.add("no token without the session", script_token(API1, "x=y") is None)
fa, fb = script_fetch(API1, CA), script_fetch(API2, CA)
C.add("the script's fetch carries a fresh nonce each time (32 hex), on either replica", all(re.fullmatch(r"[0-9a-f]{32}", x.get("nonce") or "") for x in (fa, fb))
      and fa.get("nonce") != fb.get("nonce"), (sorted(fa), sorted(fb)))
nn = script_press(API1, "go", CA, TA1, nonce="")
C.add("a press without a nonce is refused (400)", nn[0] == 400, (nn[0], nn[2]))

# ---- 2. the owner's press, as a browser makes it, on replica 1 --------------------------------------------------------------------
c0 = calls()
g, h = browser_press(API1, "go", CA)
c1 = calls(); mine = seen_for(ACC_A)
C.add("the owner's press works: 303 to the hosted address on the declared host", h is not None and h[0] == 303
      and (h[1].get("location") or "").startswith("https://%s/" % HOSTED), (h and h[0], h and h[2]))
C.add("the broker verified the call: the declared role, the presser as actor, the declared call, nothing of the browser's",
      len(mine) == 1 and mine[0]["role"] == ROLE and mine[0]["actor"] == A and mine[0]["path"] == "/api/internal/stand/go" and mine[0]["browser"] == []
      and c1["refused"] == c0["refused"], mine)
RID = mine[0]["body"].get("request") if mine else None
C.add("the call names the owner's own account (resolved from the link by the database; never B's, which A may also see) and a request id",
      bool(mine) and sorted(mine[0]["body"]) == ["request", "target"] and mine[0]["body"]["target"] == ACC_A and isinstance(RID, str), mine)
rn = node(RID, AT) if RID else None
C.add("the request id is a real node the presser wrote at its own key: the declared kind, the press, the target, the window",
      rn is not None and rn.get("by") == A and body(rn).get("kind") == "PressRequest" and body(rn).get("press") == "go" and body(rn).get("target") == ACC_A
      and body(rn).get("window") == int(time.time()) // WINDOW, rn)
NA = LAST.get("nonce")
C.add("that node sits at the presser's key <key>:<target>:<name>::<window>:<nonce>, the nonce the form carried",
      bool(NA) and RID == key_id(A, "%s:%s:go::%d:%s" % (DECL["key"], ACC_A, int(time.time()) // WINDOW, NA)) and body(rn or {"body": {}}).get("nonce") == NA, RID)

# ---- 3. a repeat press (the same idempotency key): the other replica, then both at once -------------------------------------------
rev0 = rn["rev"] if rn else None; facts0 = len((rn or {}).get("facts") or [])
h2 = script_press(API2, "go", CA, TA2, nonce=NA)
c2 = calls()
C.add("a repeat on the other replica: the same hosted address", h is not None and h2[0] == 200 and h2[2] == {"url": h[1].get("location")}, (h2[0], h2[2]))
C.add("a repeat carries the same request id to the broker, which made one thing for it (delivered twice, made once)",
      c2["delivered"].get(RID) == 2 and c2["made"].get(RID) == 1 and [s["body"]["request"] for s in seen_for(ACC_A)] == [RID, RID], (c2["delivered"], c2["made"]))
out = [None] * 8; bar = threading.Barrier(len(out))
def racer(i):
    bar.wait()
    try: out[i] = script_press((API1, API2)[i % 2], "sum", CA, TA1, number=250)
    except Exception as e: out[i] = (0, {}, repr(e))
ts = [threading.Thread(target=racer, args=(i,)) for i in range(len(out))]
[t.start() for t in ts]; [t.join() for t in ts]
c3 = calls(); sums = [s for s in seen_for(ACC_A) if s["path"].endswith("/sum")]
rids = sorted(set(s["body"]["request"] for s in sums))
C.add("eight presses at the same moment across both replicas: every one answered, all with one address",
      all(o[0] == 200 for o in out) and len(set(json.dumps(o[2], sort_keys=True) for o in out)) == 1, [(o[0], o[2]) for o in out])
C.add("…one request node (the keyed write is one row in the database), one thing made at the broker",
      len(rids) == 1 and c3["made"].get(rids[0]) == 1 and c3["delivered"].get(rids[0]) == len(out) and all(s["body"].get("units") == 250 for s in sums),
      (rids, c3["made"], c3["delivered"]))
SRID = rids[0] if len(rids) == 1 else None
sn = node(SRID, AT) if SRID else None
C.add("the number is part of the key: its node is another node than the first press's", bool(SRID) and SRID != RID and sn is not None and body(sn).get("number") == 250, sn)
hi = script_press(API2, "sum", CA, TA2, number=250, nonce=N2); ci = calls()
ids = sorted(set(s["body"]["request"] for s in seen_for(ACC_A) if s["path"].endswith("/sum")))
C.add("a new intent (another nonce, the same number, the same window) is a new request with its own hosted address, never the first one's",
      hi[0] == 200 and len(ids) == 2 and hi[2] != out[0][2] and sum(ci["made"].get(i, 0) for i in ids) == 2, (hi[0], hi[2], ids))
hi2 = script_press(API1, "sum", CA, TA1, number=250, nonce=N2); hi3 = script_press(API2, "sum", CA, TA2, number=250)
C.add("…and each intent stays idempotent on either replica (its own address again, nothing new made)", hi2[2] == hi[2] and hi3[2] == out[0][2]
      and sum(calls()["made"].get(i, 0) for i in ids) == 2, (hi2[2], hi3[2]))
h3 = script_press(API1, "sum", CA, TA1, number=300)
C.add("another number is another request", h3[0] == 200 and len(set(s["body"]["request"] for s in seen_for(ACC_A) if s["path"].endswith("/sum"))) == 3, (h3[0], h3[2]))

# ---- 4. redelivery changes nothing -------------------------------------------------------------------------------------------------
for api in (API1, API2, API1, API2): script_press(api, "go", CA, TA1, nonce=NA)
h5 = ask(API2, "POST", "/press/go", {"Cookie": CA, "Accept": BROWSER_ACCEPT, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"},
         {"token": TA1, "nonce": NA})                                    # the browser re-sends the same form (a reload of the POST)
rn2 = node(RID, AT); c4 = calls()
C.add("redelivered five more times on both replicas (the same nonce): the same address, the same request id every time",
      h5 is not None and h5[0] == 303 and h5[1].get("location") == (h[1].get("location") if h else None) and set(s["body"]["request"] for s in seen_for(ACC_A) if s["path"].endswith("/go")) == {RID})
C.add("…the request node is untouched (same revision, same body, no new fact) and the broker made nothing new",
      rn2 is not None and rn2["rev"] == rev0 and body(rn2) == body(rn) and len(rn2.get("facts") or []) == facts0 and c4["made"].get(RID) == 1, (rev0, rn2 and rn2["rev"], c4["made"].get(RID)))

# ---- 5. another signed-in person never presses the owner's account -----------------------------------------------------------------
TM = script_token(API1, CM); n_a = len(seen_for(ACC_A)); made = dict(calls()["made"])
hm = script_press(API1, "go", CM, TM)
C.add("another signed-in person who may SEE the account presses: refused (not linked), nothing called",
      hm[0] == 404 and hm[2] == {"status": "refused", "code": "not_linked"} and len(seen_for(ACC_A)) == n_a and calls()["made"] == made, (hm[0], hm[2]))
ml = link(ACC_A, M, LINK, MT)                                           # she tries to link the owner's account to herself
hm2 = script_press(API2, "go", CM, TM)
C.add("…and after she tries to link the account to herself (the database %s her link): still refused, nothing called"
      % ("refused" if ml[0] not in (200, 201) else "took"), hm2[0] == 404 and len(seen_for(ACC_A)) == n_a and calls()["made"] == made, (ml, hm2[0], hm2[2]))
FAKE = keyed("ps:%s:holder:m" % NONCE, {"kind": "Holder", "name": "her own"}, tok=MT); fl = link(FAKE, M, LINK, MT)
hm3 = script_press(API1, "go", CM, TM)
C.add("…and a node of the declared kind she made and linked to herself is never a target (the group did not write it)",
      hm3[0] == 404 and not seen_for(FAKE) and calls()["made"] == made, (fl, hm3[0], hm3[2]))
hx = script_press(API1, "go", CM, TA1)
C.add("the owner's press token with her session: refused (403), nothing called", hx[0] == 403 and calls()["made"] == made, (hx[0], hx[2]))
hb = script_press(API2, "go", CB, script_token(API2, CB))
sb = seen_for(ACC_B)
C.add("B's press names B's account, as B", hb[0] == 200 and len(sb) == 1 and sb[0]["actor"] == B and sb[0]["body"]["request"] != RID, (hb[0], hb[2], sb))

# ---- 6. only this site's own form ---------------------------------------------------------------------------------------------------
made = dict(calls()["made"]); dl = dict(calls()["delivered"])
for what, kw in (("another site's Origin", {"origin": "https://evil.example", "site": "cross-site"}), ("Origin null", {"origin": "null"}),
                 ("Sec-Fetch-Site cross-site", {"site": "cross-site"})):
    hc = script_press(API1, "sum", CA, TA1, number=777, **kw)
    C.add("cross-site press with the owner's real token and session refused: %s -> 403" % what, hc[0] == 403, (hc[0], hc[2]))
hc = ask(API1, "POST", "/press/go", {"Authorization": "Bearer " + AT, "Accept": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}, {"token": TA1})
C.add("a bearer token never presses (403)", hc[0] == 403, (hc[0], hc[2]))
c5 = calls()
C.add("none of the refused presses reached the broker or wrote a request", c5["made"] == made and c5["delivered"] == dl
      and node(key_id(A, "%s:%s:sum:777:%d:%s" % (DECL["key"], ACC_A, int(time.time()) // WINDOW, N1)), AT) is None)

# ---- 7. two accounts the group linked to one person: never a first match --------------------------------------------------------------
ACC_B2 = keyed("ps:%s:holder:b2" % NONCE, {"kind": "Holder", "name": "b's second"}); must_link(ACC_B2, B, LINK); must_link(B, ACC_B2, "see")
hb2 = script_press(API1, "go", CB, script_token(API1, CB))
C.add("two linked accounts: refused (linked twice), nothing called", hb2[0] == 409 and hb2[2] == {"status": "refused", "code": "linked_twice"}
      and not seen_for(ACC_B2) and len(seen_for(ACC_B)) == 1, (hb2[0], hb2[2]))

# ---- off again: uninstalling the Setup (ending it) takes its declaration away ---------------------------------------------------
st, r = call("POST", "/v1/batch", {"ops": [{"op": "end", "id": SU, "reason": "uninstalled"}]}, tok=T)
t_end = time.time() + 10                              # a replica reads the declarations again within DECL_TTL_S (5 s)
while time.time() < t_end and ask(API2, "GET", "/press/go", {"Cookie": CA, "Accept": BROWSER_ACCEPT})[0] == 200: time.sleep(0.1)
off = ask(API2, "POST", "/press/go", {"Cookie": CA, "Accept": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}, {"token": TA1})
C.add("the Setup uninstalled: the press is gone on the other replica within the declarations' cache (no call)", st == 200 and off[0] != 200 and calls()["made"] == c5["made"], (st, r, off[0]))
C.done("press_stand_test")
