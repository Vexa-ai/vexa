"""shared/deploy/proofs/test/worker_test.py · the worker inside brain-api runs automations as fixed actions, against a stub broker that follows
broker.v1 (shared/deploy/proofs/test/stubbroker.py). Needs a seeded stand: two brain-api processes on one database (BRAIN_API, API2), both with
BRAIN_OPERATOR, BRAIN_BROKER_URL and BRAIN_BROKER_SIGNING_KEY; the webapp origin (WEBAPP, dev mock sign-in) for the signed-in routes;
the stub broker (BROKER) for its call counts; BRAIN_SIGNER_KEY to mint stand tokens.

The design's 11 tests are W1..W11; A1..A5 cover the four sealed additions and the cause."""
import json, os, sys, time, urllib.request, urllib.error, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "core", "api"))
import client
from client import Checks, call, token, fid
import seedkeys as _sk; _sk.OPERATOR = os.environ.get("BRAIN_OPERATOR") or _sk.OPERATOR   # the operator this client acts for (brain-api reads it from the database)
from seedkeys import key_id, space_key_id as key_id_space
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)

C = Checks()
_add = C.add
def _loud(name, ok, detail=""):
    if not ok and detail: print("  detail: " + json.dumps(detail, default=str)[:3000], flush=True)
    _add(name, ok, detail)
C.add = _loud
OP = os.environ.get("BRAIN_OPERATOR") or fid(1)
T = token(OP)
API2 = os.environ.get("API2", "").rstrip("/")
WEB = os.environ.get("WEBAPP", "http://127.0.0.1:8081").rstrip("/")
BROKER = os.environ.get("BROKER", "http://127.0.0.1:8099").rstrip("/")
NONCE = uuid.uuid4().hex[:8]
OPK = lambda k: key_id(OP, k)
WK = OPK("core:worker")                                           # W3: the worker's identity


def get(url, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=30) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b"null")
        except ValueError: return e.code, None


def req(method, url, body=None, headers=None):
    h = dict(headers or {}); data = None
    if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=30) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b"null")
        except ValueError: return e.code, None


def node(nid, tok=T):
    st, n = call("GET", "/v1/node/%s?facts_limit=200" % nid, tok=tok)
    return n if st == 200 else None


def body(n): return json.loads(n["body"]) if isinstance(n["body"], str) else n["body"]


def keyed(key, b, tok=T, inside=None):
    ops = [{"op": "node", "key": key, "body": b, "as": "n"}]
    for d in ([inside] if isinstance(inside, str) else inside or []): ops.append({"op": "link", "src": "n", "dst": d, "kind": "in"})
    st, r = call("POST", "/v1/batch", {"ops": ops}, tok=tok)
    assert st == 200, (key, st, r)
    return r["results"][0]["id"]


def link(src, dst, kind, tok=T):
    st, r = call("POST", "/v1/link", {"src": src, "dst": dst, "kind": kind}, tok=tok)
    assert st in (200, 201, 409), (src, dst, kind, st, r)


def fact(n, b, source, tok=T): return call("POST", "/v1/fact", {"node": n, "body": b, "source": source}, tok=tok)


def edit(nid, fn, tok=T):
    n = node(nid, tok); b = fn(body(n))
    st, r = call("PUT", "/v1/node/%s" % nid, {"rev": n["rev"], "body": b}, tok=tok)
    assert st == 200, (nid, st, r)
    return r["rev"]


def facts(nid, pred, tok=T):
    n = node(nid, tok)
    return [f for f in (n or {}).get("facts", []) if isinstance(f.get("body"), dict) and pred(f)]


def runs(aid): return facts(aid, lambda f: f["source"] == "worker" and f["body"].get("kind") == "run")
def answers(aid):                                                 # W3: a request's answer goes on the run's Work item, newest run first
    return [f for r in runs(aid) for f in facts(r["body"]["item"], lambda f: f["source"] == "worker" and f["body"].get("kind") == "answer")]


def wait(fn, secs=30, step=1.0):
    end = time.time() + secs
    while time.time() < end:
        x = fn()
        if x: return x
        time.sleep(step)
    return fn()


# step 54 NODATA: the worker starts nothing without the operator's Limits record (limits.py); the stand seeds the product's one
LIM0 = json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json")))
LIMID = keyed("operator:limits", LIM0)
def limits(**vals):                                               # the operator edits its Limits record (limits.py); no argument: the seeded one
    b = json.loads(json.dumps(LIM0)); b["values"].update(vals)
    st, r = call("GET", "/v1/node/%s" % LIMID, tok=T); assert st == 200, (st, r)
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "edit", "id": LIMID, "rev": r["rev"], "body": b}]}, tok=T); assert st == 200, (vals, st, r)
COLL = keyed("wt:%s:scope" % NONCE, {"kind": "Collection", "name": "worker test %s" % NONCE})
AUTOS, QUEUE = OPK("worker:automations"), OPK("worker:queue")
ALL = "00000000-0000-0000-0000-000000000001"
# the worker runs only an Automation whose identity a live Setup holds (landed on "all", not ended). This test's automations are
# installed by a Setup of its own: install() lands its next version holding every identity so far, BEFORE the automation is filed
# (else the worker would first write it a "not installed" run). The section below lands its own Setup to show the rule itself.
HELD_IDS = []
def land(name, ver, holds):
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "install"},       # S7: a landing on "all" is made only in an install batch
        {"op": "node", "key": "wt:%s:setup:%s:%d" % (NONCE, name.replace(" ", "-"), ver), "body": {"kind": "Setup", "name": name, "version": ver, "holds": holds}, "as": "s"},
        {"op": "link", "src": ALL, "dst": "s", "kind": 110}]}, tok=T)
    assert st == 200, (name, ver, st, r)
    return next(x["id"] for x in r["results"] if "rev" in x)
def install(i):
    HELD_IDS.append(i); land("worker test %s" % NONCE, len(HELD_IDS), list(HELD_IDS))


def automation(name, b, scope=COLL, grant=True):
    """the operator writes an automation at a key (so its id is known first) and its identity at automation-identity:<id>"""
    key = "wt:%s:auto:%s" % (NONCE, name); aid = OPK(key); idn = OPK("automation-identity:%s" % aid)
    keyed("automation-identity:%s" % aid, {"kind": "Identity", "automation": aid})
    if grant: link(idn, scope, "change")
    install(idn)                                                  # a live Setup holds its identity before it is filed
    full = dict({"kind": "Automation", "name": name, "run_as": idn, "scope": scope}, **b)
    keyed(key, full, inside=AUTOS)
    return aid, idn


# ---- off by default -------------------------------------------------------------------------------------------------------
def setting(k, v):                                               # step 54: the core's own settings, set by the operator
    st, r = call("POST", "/v1/setting", {"key": k, "value": v}, tok=T); assert st == 200, (k, st, r)
# the test owns its start (D47): worker_on off here
setting("worker_on", False)
time.sleep(3)
a_off, _ = automation("off", {"trigger": {"every": 60}, "steps": [{"action": "write_fact", "on": COLL, "body": {"kind": "tick"}}]})
time.sleep(5)
C.add("off by default: with worker_on off nothing runs", not runs(a_off))
def new_person(name):
    pid = str(uuid.UUID(int=uuid.uuid4().int & ~(0xF000 << 64) | (0x8000 << 64))); tk = token(pid)
    call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tk)
    return pid, tk
BRK, BT = new_person("broker")                                    # the broker's identity: hooks and grant activations count only from it
setting("broker_identity", BRK); setting("worker_on", True)

# ---- W1, W5: a schedule asks the broker; the mapping writes facts; a repeat writes once; two replicas run each item once ----
mp = keyed("wt:%s:map:clock" % NONCE, {"kind": "Mapping", "each": "items[*]", "key": "id", "cursor": "next",
                                       "node": {"in": COLL, "kind": "Tick", "match": "external_id"},
                                       "fields": {"n": "n", "at": "at"}, "as": {"n": "int", "at": "time"}})
a1, id1 = automation("clock", {"trigger": {"every": 60}, "steps": [{"action": "request", "connection": "clock", "call": "items",
                                                                   "args": {"cursor": {"copy": "cursor"}}, "as": "self", "mapping": mp}]})
tick = keyed("wt:%s:tick" % NONCE, {"kind": "Note", "name": "ticks"}, inside=COLL)
h0 = int(time.time() // 3600)                                     # W5: the clock hour its first slot can fall in
a5, _ = automation("two-replicas", {"trigger": {"every": 60}, "steps": [{"action": "write_fact", "on": tick, "body": {"kind": "tick"}}]})
r1 = wait(lambda: runs(a1), 75)
C.add("W1 a schedule ran its request", r1 and r1[0]["body"]["state"] == "done", r1)
ta, tb = key_id(id1, "clock:external_id:a"), key_id(id1, "clock:external_id:b")
ma = facts(ta, lambda f: f["body"].get("kind") == "mapped")
C.add("W1 the mapping wrote a fact per item, converted (int, time in UTC), source broker:clock",
      len(ma) == 1 and ma[0]["body"]["fields"] == {"n": 1, "at": "2026-11-24T09:00:00Z"} and ma[0]["source"] == "broker:clock", ma)
mb = facts(tb, lambda f: f["body"].get("kind") == "mapped")
C.add("W1 a value that does not convert is left out and named; nothing is guessed",
      len(mb) == 1 and "n" not in mb[0]["body"]["fields"] and mb[0]["body"].get("skipped") == ["n"], mb)
ans = answers(a1)
C.add("A3 the request's answer is written back as a fact (status ok, 2 written)", ans and ans[0]["body"]["status"] == "ok" and ans[0]["body"]["written"] == 2, ans)
cur = facts(a1, lambda f: f["body"].get("kind") == "cursor")
C.add("W1 the cursor is kept on the automation", cur and cur[0]["body"]["value"] == "c1", cur)
rid = ans[0]["body"]["request_id"] if ans else None
_, calls = get(BROKER + "/calls")
C.add("W1 the broker's service was called once for that request id", rid and calls.get(rid) == 1, calls)
item = r1[0]["body"]["item"] if r1 else None
it1 = node(item) if item else None                                # W3: the worker writes the item at its own key; the operator can no longer repeat it
C.add("W1 the item is keyed: the worker's node at work:<automation>/<slot>, so a repeat of the slot finds it (W3)",
      it1 and it1["by"] == WK and item == key_id(WK, "work:%s/%s" % (a1, body(it1)["trigger"])), it1 and (it1["by"], item))
C.add("W1 the record facts of a mapped node carry the cause (automation, item, depth 1)",
      any((f["body"].get("cause") or {}).get("automation") == a1 and f["body"]["cause"]["depth"] == 1 for f in facts(ta, lambda f: f["source"] == "core")))
# W5 counts slots by their Work items, not by run facts: an every under an hour files a done run fact only on each
# replica's first ok run per clock hour (worker.py last_run, state per process), so slots split 2+1 across replicas give 3 ticks and
# 2 run facts. What matters: each slot is one Work item (work:<automation>/every/<e>/<slot>, the worker's key) and ran exactly once.
def tick_facts(): return facts(tick, lambda f: f["body"].get("kind") == "tick")
wait(lambda: len(tick_facts()) >= 3, 200, 2)
time.sleep(3); h1 = int(time.time() // 3600)
ticks = tick_facts(); titems = [(f["body"].get("cause") or {}).get("item") for f in ticks]
wb = {i: (lambda n: body(n) if n else None)(node(i)) for i in set(titems) if i}
trig = [(wb.get(i) or {}).get("trigger") for i in titems]
C.add("W5 with two replicas each slot ran exactly once (one tick per Work item, one Work item per slot, no duplicates)",
      len(ticks) >= 3 and all(titems) and len(set(titems)) == len(titems) and all(wb.get(i) for i in titems)
      and all((wb[i] or {}).get("automation") == a5 for i in titems) and all(isinstance(t, str) and t.startswith("every/60/") for t in trig)
      and len(set(trig)) == len(trig) and all(i == key_id(WK, "work:%s/%s" % (a5, t)) for i, t in zip(titems, trig)),
      (len(ticks), titems, trig))
r5 = runs(a5); ritems = [r["body"]["item"] for r in r5]
C.add("W5 run facts follow the hourly rule: at least one, at most one per replica per clock hour, each a done run of a distinct ticked item",
      1 <= len(r5) <= 2 * (h1 - h0 + 1) and len(set(ritems)) == len(ritems) and set(ritems) <= set(titems)
      and all(r["body"]["state"] == "done" for r in r5), (len(r5), h1 - h0 + 1, ritems))
r1b = wait(lambda: len(runs(a1)) >= 2, 10)
_, seen = get(BROKER + "/seen")
C.add("W1 the next slot sent the kept cursor back", any(s.get("connection") == "clock" and s.get("args", {}).get("cursor") == "c1" for s in seen), seen[-3:])

# ---- W2: a false when does nothing ----------------------------------------------------------------------------------------
a2, _ = automation("when", {"trigger": {"on": "change", "kind": "Card2", "field": "stage"},
                            "when": {"all": [{"path": "record.stage", "op": "eq", "value": "Go"}]},
                            "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "went", "stage": {"copy": "record.stage"}}}]})
c2 = keyed("wt:%s:c2" % NONCE, {"kind": "Card2", "stage": "Start"}, inside=COLL)
edit(c2, lambda b: dict(b, stage="No")); time.sleep(6)
edit(c2, lambda b: dict(b, stage="Go"))
went = wait(lambda: facts(c2, lambda f: f["body"].get("kind") == "went"), 60)
C.add("W2 a false when wrote nothing; the true one wrote once, copying the field", len(went) == 1 and went[0]["body"]["stage"] == "Go", went)

# ---- W3: an identity without change rights is refused, nothing written ---------------------------------------------------
locked = keyed("wt:%s:locked" % NONCE, {"kind": "Note", "name": "not the automation's"})
a3, _ = automation("refused", {"trigger": {"on": "create", "kind": "Poke"}, "steps": [{"action": "write_fact", "on": locked, "body": {"kind": "x"}}]})
keyed("wt:%s:poke" % NONCE, {"kind": "Poke"}, inside=COLL)
r3 = wait(lambda: runs(a3), 60)
C.add("W3 refused: run_as may not change the target", r3 and r3[0]["body"]["state"] == "refused", r3)
C.add("W3 and nothing was written on it", not facts(locked, lambda f: f["body"].get("kind") == "x"))

# ---- W4: a chain has no length limit (2 Dec 2026; it stopped at depth 3 before): six automations in a row all run ------------
ids = []
for i in range(6):
    a, idn = automation("chain%d" % i, {"trigger": {"on": "create", "kind": "K%d" % i},
                                        "steps": [{"action": "create", "in": COLL, "key": {"copy": "record.n"}, "body": {"kind": "K%d" % (i + 1), "n": {"copy": "record.n"}}}]})
    ids.append((a, idn))
keyed("wt:%s:k0" % NONCE, {"kind": "K0", "n": NONCE}, inside=COLL)
r6 = wait(lambda: runs(ids[5][0]), 90)
k3 = node(key_id(ids[2][1], NONCE)); k6 = node(key_id(ids[5][1], NONCE))
C.add("W4 the sixth ran, done, and K6 exists", r6 and r6[0]["body"]["state"] == "done" and k6 is not None, r6)
C.add("W4 K6's create record carries cause depth 6 and one chain from the first write",
      k6 and any((f["body"].get("cause") or {}).get("depth") == 6 and ((f["body"]["cause"].get("chain") or {}).get("id") or "").startswith("event:")
                 for f in k6.get("facts", []) if f["source"] == "core"), k6 and [f["body"].get("cause") for f in k6.get("facts", [])])

# ---- W6: a replayed hook writes one fact (and fires once) ----------------------------------------------------------------
hc = keyed("wt:%s:conn" % NONCE, {"kind": "Connection", "name": "stripe"}, inside=COLL)
link(BRK, hc, "change")
a6, _ = automation("hook", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
                            "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen-hook", "event": {"copy": "fact.event_id"}}}]})
time.sleep(3)
hk = {"kind": "hook", "connection": "stripe", "event_id": "evt_%s" % NONCE, "body": {"type": "invoice.paid"}}
s1, _ = fact(hc, hk, "broker:stripe", tok=BT); s2, b2 = fact(hc, hk, "broker:stripe", tok=BT)
fake = dict(hk, event_id="evt_fake_%s" % NONCE); fact(hc, fake, "broker:stripe")        # the operator, not the broker
C.add("W6 the replay is 409 and writes nothing", s1 == 201 and s2 == 409, (s1, s2, b2))
sh = wait(lambda: facts(hc, lambda f: f["body"].get("kind") == "seen-hook"), 60); time.sleep(4)
C.add("W6 one hook fact from the broker, one run", len(facts(hc, lambda f: f["body"].get("kind") == "seen-hook")) == 1)
C.add("S2 a hook fact written by anyone but the broker's identity fires nothing", not facts(hc, lambda f: f["body"].get("kind") == "seen-hook" and f["body"].get("event") == fake["event_id"]))

# ---- W7: an undeclared call is refused; A4: on_fail runs; the last run is visible ------------------------------------------
a7, _ = automation("undeclared", {"trigger": {"on": "create", "kind": "Ask"}, "steps": [{"action": "request", "connection": "shop", "call": "charge", "as": "self"}],
                                  "on_fail": [{"action": "write_fact", "on": "record", "body": {"kind": "fell"}}]})
ask = keyed("wt:%s:ask" % NONCE, {"kind": "Ask"}, inside=COLL)
r7 = wait(lambda: runs(a7), 60)
a7ans = answers(a7)
C.add("W7 an undeclared call is refused, and the refusal is written back as an answer fact",
      r7 and r7[0]["body"]["state"] == "refused" and a7ans and a7ans[0]["body"]["status"] == "refused", (r7, a7ans))
C.add("A3 on_fail ran", facts(ask, lambda f: f["body"].get("kind") == "fell"))
viewer = str(uuid.UUID(int=uuid.uuid4().int & ~(0xF000 << 64) | (0x8000 << 64)))
VT = token(viewer); call("POST", "/v1/node", {"id": viewer, "body": {"kind": "Person", "name": "viewer"}}, tok=VT)
link(viewer, a7, "see")
vr = facts(a7, lambda f: f["source"] == "worker" and f["body"].get("kind") == "run", tok=VT)
hidden = facts(a7, lambda f: f["source"] == "worker" and f["body"].get("kind") != "run", tok=VT)
C.add("A4 and only the run record: the worker's other notes stay with those who may change it (its answers sit on the item, W3)",
      not hidden and answers(a7) and not facts(a7, lambda f: f["body"].get("kind") == "answer"), hidden)
C.add("A4 the last run {state, reason, at} is visible to whoever sees the automation", vr and vr[0]["body"]["state"] == "refused" and vr[0]["body"].get("reason") and vr[0]["body"].get("at"),
      ("viewer reads", call("GET", "/v1/node/%s?fact_kinds=run" % a7, tok=VT)[0], "op sees", len(runs(a7)), vr))

# ---- W8: a Work item the operator writes by hand is refused (W3: only the worker's items run; "changed" is in worker_own_identity_test.py) ----
a8, _ = automation("edited", {"trigger": {"on": "create", "kind": "Never"}, "steps": [{"action": "write_fact", "on": COLL, "body": {"kind": "w8"}}]})
keyed("work:%s/manual" % a8, {"kind": "Work", "automation": a8, "automation_rev": node(a8)["rev"], "trigger": "manual", "input": {}, "depth": 1}, inside=QUEUE)
t8 = time.time(); r8 = wait(lambda: runs(a8), 60); print("  (W8 waited %.0f s)" % (time.time() - t8))
w8why = [f["body"].get("why") for f in (node(OPK("work:%s/manual" % a8)) or {}).get("facts", []) if f["body"].get("op") == "refused"]
C.add("W8 refused: the operator's hand-written item is not the worker's (W3)", r8 and r8[0]["body"]["state"] == "refused" and w8why == ["the work item was not written by the worker"],
      (r8, w8why))
C.add("W8 and nothing ran", not facts(COLL, lambda f: f["body"].get("kind") == "w8"))

# ---- A1: failed is retried with the same id, never kept --------------------------------------------------------------------
a9, _ = automation("flaky", {"trigger": {"on": "create", "kind": "Flaky"}, "steps": [{"action": "request", "connection": "flaky", "call": "get", "as": "self"}]})
keyed("wt:%s:flaky" % NONCE, {"kind": "Flaky"}, inside=COLL)
r9 = wait(lambda: runs(a9), 60)
a9ans = answers(a9)
_, calls = get(BROKER + "/calls")
C.add("A1 a failed request was sent again with the same id and then answered ok (service called twice)",
      r9 and r9[0]["body"]["state"] == "done" and a9ans and a9ans[0]["body"]["status"] == "ok" and calls.get(a9ans[0]["body"]["request_id"]) == 2, (r9, a9ans, calls))

# ---- A2: a person is named only under their grant naming this automation -------------------------------------------------
person = str(uuid.UUID(int=uuid.uuid4().int & ~(0xF000 << 64) | (0x8000 << 64))); PT = token(person)
call("POST", "/v1/node", {"id": person, "body": {"kind": "Person", "name": "grantor"}}, tok=PT)
a10, id10 = automation("grant", {"trigger": {"on": "create", "kind": "PRead"}, "steps": [{"action": "request", "connection": "people", "call": "read", "as": {"copy": "record.who"}}]})
keyed("wt:%s:pr1" % NONCE, {"kind": "PRead", "who": person}, inside=COLL)
r10 = wait(lambda: runs(a10), 60)
C.add("A2 no grant: refused before anything is sent", r10 and r10[0]["body"]["state"] == "refused" and "grant" in r10[0]["body"]["reason"], [r["body"] for r in runs(a10)])
gid = keyed("grant:people:%s" % id10, {"kind": "Grant", "connection": "people", "person": person, "automation": id10, "expires": "2027-02-24T00:00:00Z"}, tok=PT)
link(OP, gid, "change", tok=PT); link(BRK, gid, "change", tok=PT)
fact(gid, {"kind": "grant", "state": "active", "at": "2026-11-24T16:00:00Z"}, "broker:people", tok=BT)
keyed("wt:%s:pr2" % NONCE, {"kind": "PRead", "who": person}, inside=COLL)
r10b = wait(lambda: len(runs(a10)) >= 2 and runs(a10), 60)
C.add("A2 the person's grant naming this automation: the request went out as them", r10b and r10b[0]["body"]["state"] == "done", [r["body"] for r in runs(a10)])
_, seen = get(BROKER + "/seen")
C.add("A2 the broker got as = the person and the grant id", any(s.get("as") == person and s.get("grant") == gid for s in seen))
fact(gid, {"kind": "grant", "state": "revoked", "at": "2026-11-24T16:05:00Z"}, "broker:people", tok=PT)
keyed("wt:%s:pr3" % NONCE, {"kind": "PRead", "who": person}, inside=COLL)
r10c = wait(lambda: len(runs(a10)) >= 3 and runs(a10), 60)
C.add("A2 revoked: refused again", r10c and r10c[0]["body"]["state"] == "refused", [r["body"] for r in runs(a10)])
fact(gid, {"kind": "grant", "state": "active", "at": "2026-11-24T16:06:00Z"}, "broker:people", tok=BT)
keyed("wt:%s:pr4" % NONCE, {"kind": "PRead", "who": person}, inside=COLL)
r10d = wait(lambda: len(runs(a10)) >= 4 and runs(a10), 60)
C.add("S3 revoked is final: an «active» written after it does not bring the grant back", r10d and r10d[0]["body"]["state"] == "refused" and r10d[0]["body"]["reason"] == "grant ended", [r["body"] for r in runs(a10)])
# ---- W1: a fact-only when is read at the event (false: no work item); an automation another identity edited is refused, loudly ----
aw, _ = automation("fact-when", {"trigger": {"on": "fact", "kind": "WhenK", "fact_kind": "mark"},
                                 "when": {"all": [{"path": "fact.status", "op": "eq", "value": "go"}]},
                                 "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]})
wk = keyed("wt:%s:whenk" % NONCE, {"kind": "WhenK"}, inside=COLL); time.sleep(3)
sn, fn_ = fact(wk, {"kind": "mark", "status": "stop"}, "test"); sg, fg = fact(wk, {"kind": "mark", "status": "go"}, "test")
rw = wait(lambda: runs(aw), 60); time.sleep(3)
item_n = node(key_id(WK, "work:%s/fact/%s" % (aw, fn_["id"]))) if sn == 201 else None   # W3: the worker's items, at its seed key
item_g = node(key_id(WK, "work:%s/fact/%s" % (aw, fg["id"]))) if sg == 201 else None
C.add("W1 a fact-only when false at the event leaves no work item; true, one, and it ran done",
      sn == sg == 201 and item_n is None and item_g is not None and len(rw) == 1 and rw[0]["body"]["state"] == "done" and rw[0]["body"]["item"] == item_g["id"]
      and len(facts(wk, lambda f: f["body"].get("kind") == "marked")) == 1, (sn, sg, item_n and item_n["id"], [r["body"] for r in rw or []]))
EDITOR, ET = new_person("editor")
ao_, _ = automation("not-the-operators", {"trigger": {"on": "create", "kind": "NotOpK"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "x"}}]})
link(EDITOR, ao_, "change"); edit(ao_, lambda b: dict(b, name="edited by another identity"), tok=ET)
ro_ = wait(lambda: runs(ao_), 30)
C.add("W1 an automation whose current revision another identity wrote shows a refused run fact, reason not the operator's, within one load",
      ro_ and ro_[0]["body"]["state"] == "refused" and ro_[0]["body"].get("reason") == "not the operator's" and ro_[0]["body"].get("rev") == 2, ro_ and ro_[0]["body"])
WORDS = {"grant ended", "no grant", "loop", "cap", "limits", "changed after queued", "schedule reads the trigger", "broker failed", "broker refused",
         "core refused", "internal", "mapping refused", "no rights", "not runnable", "failed", "refused", "contract refused", "not the operator's", "nothing to do", "conflict"}   # W1; 12 Dec 2026: nothing to do, conflict
allr = [r["body"].get("reason") for a_ in (a3, a7, a8, a10, ids[3][0], ao_) for r in runs(a_) if r["body"].get("reason")]
allr = [r.split(": ")[0] if r.startswith("broker ") else r for r in allr]   # a broker refusal reads "broker refused: <the broker's own word>"
C.add("run records name only fixed words (the full reason stays on the item, for those who may change it)", allr and set(allr) <= WORDS, sorted(set(allr)))

# ---- B1: two automations writing to each other stop as a loop (run_as's own facts carry the cause and its chain; W3: answers trigger nothing) ----
PONG = keyed("wt:%s:pong" % NONCE, {"kind": "Collection", "name": "pong"})
BALL = keyed("wt:%s:ball" % NONCE, {"kind": "Ball"}, inside=PONG)             # the node the loop writes on, in its own scope
pa_, pida = automation("pong-a", {"trigger": {"on": "fact", "kind": "Ball", "fact_kind": "ping"},
                                  "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "pong"}}]}, scope=PONG)
pb_, pidb = automation("pong-b", {"trigger": {"on": "fact", "kind": "Ball", "fact_kind": "pong"},
                                  "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "ping"}}]}, scope=PONG)
pk, _ = automation("pong-kick", {"trigger": {"on": "create", "kind": "Kick"}, "steps": [{"action": "write_fact", "on": BALL, "body": {"kind": "ping"}}]}, scope=PONG)
pc_, pidc = automation("pong-runs", {"trigger": {"on": "fact", "kind": "Automation", "fact_kind": "run"},
                                    "steps": [{"action": "request", "connection": "clock", "call": "items", "as": "self"}]}, scope=PONG)
link(pidc, PONG, "see")
for a_ in (pa_, pb_, pk, pc_): link(a_, PONG, "in")                  # the three automations are also filed in the loop's own scope
for i_ in (pida, pidb): link(i_, PONG, "see")
keyed("wt:%s:kick" % NONCE, {"kind": "Kick"}, inside=PONG)
time.sleep(45); na = sum(len(runs(x)) for x in (pa_, pb_, pc_)); time.sleep(20); nb = sum(len(runs(x)) for x in (pa_, pb_, pc_))
deep = [r for r in runs(pa_) + runs(pb_) if r["body"]["state"] == "refused" and r["body"].get("reason") == "loop"]
C.add("B1 run_as's facts carry the cause: a loop of facts it writes, with a watcher on run facts, stops as a loop (no more runs)", na and na == nb and deep and not runs(pc_), (na, nb, len(deep), len(runs(pc_))))
STOPS = OPK("worker:stops")
st_ = [x for x in (call("GET", "/v1/walk?node=%s&kind=in&dir=in&depth=1&lim=500" % STOPS, tok=T)[1] or {}).get("results", [])]
C.add("B1 the stop is loud: a chain node filed in worker:stops with a stop fact, reason loop",
      any(f["body"].get("kind") == "stop" and f["body"].get("reason") == "loop" for x in st_ for f in (node(x["id"]) or {}).get("facts", [])), len(st_))
# ---- B2: the answer lands only where run_as may write --------------------------------------------------------------------
ab2, _ = automation("answer-on", {"trigger": {"on": "create", "kind": "AnsOn"}, "steps": [{"action": "request", "connection": "clock", "call": "items", "as": "self", "on": {"copy": "record.target"}}]})
keyed("wt:%s:anson" % NONCE, {"kind": "AnsOn", "target": locked}, inside=COLL)
rb2 = wait(lambda: runs(ab2), 60)
C.add("B2 an answer aimed at a node run_as may not change is refused, nothing written there",
      rb2 and rb2[0]["body"]["state"] == "refused" and not facts(locked, lambda f: f["body"].get("kind") == "answer"), rb2)
# ---- S7: a schedule may not read a trigger node --------------------------------------------------------------------------
as7, _ = automation("schedule-record", {"trigger": {"every": 60}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "x"}}]})
r7s = wait(lambda: runs(as7), 75)
C.add("S7 a schedule whose steps name record is refused", r7s and r7s[0]["body"]["state"] == "refused" and "schedule" in r7s[0]["body"]["reason"], r7s)
# ---- S1: a cause and an automation source are never a caller's ----------------------------------------------------------
fs, fb = fact(COLL, {"kind": "x"}, "automation:%s" % a1)
C.add("S1 a caller may not write source automation:<id>", fs == 403, (fs, fb))
fs2, fb2 = fact(COLL, {"kind": "forged", "cause": {"automation": a1, "rev": 1, "item": a1, "depth": 1}}, "test")
C.add("S1 a caller's own cause key is refused (400), never stored", fs2 == 400 and not facts(COLL, lambda f: f["body"].get("kind") == "forged"), (fs2, fb2))
s3h, _ = fact(hc, dict(hk, event_id="evt_taken_%s" % NONCE), "broker:stripe"); s3b, _ = fact(hc, dict(hk, event_id="evt_taken_%s" % NONCE), "broker:stripe", tok=BT)
C.add("S2 someone else writing an event id first does not block the broker's own hook", s3h == 201 and s3b == 201, (s3h, s3b))

# ---- T1..T5: tally, a new Entry tallied from its table node's data; sum over a holder (core_sum) ---------------------------
TABLE = {"kind": "Table", "unit": "u", "factors": [{"what": "base", "per_minute": 5000}, {"what": "extra", "per_minute": 3333}],
         "choose": {"inputs": {"phase": {"p1": "count"}, "mode": {"metered": "count", "inclusive": "zero"},
                               "result": {"ok": "count", "failed": "count", "absent": "none"}},
                    "uses": [{"factor": "base"}, {"factor": "extra", "when": {"source": ["own"], "outcome": ["ok"]}}]}}
table = keyed("wt:%s:table" % NONCE, TABLE, inside=COLL)
cp = lambda k: {"copy": "record." + k}
TALLY = {"action": "tally", "on": "record", "table": table, "start": cp("started"), "end": cp("ended"),
         "inputs": {k: cp(k) for k in ("phase", "mode", "result", "source", "outcome")}}
a11, id11 = automation("tally", {"trigger": {"on": "create", "kind": "Entry"}, "steps": [TALLY]})
USE = {"kind": "Entry", "started": "2026-07-28T09:55:00Z", "ended": "2026-07-28T10:05:30Z", "result": "ok", "source": "none",
       "outcome": "off", "mode": "metered", "phase": "p1"}
ch = {name: keyed("wt:%s:entry:%s" % (NONCE, name), dict(USE, **kw), inside=COLL) for name, kw in (
    ("plain", {}), ("extra", {"source": "own", "outcome": "ok"}), ("absent", {"result": "absent", "started": None, "ended": None}),
    ("zero", {"ended": USE["started"]}), ("inclusive", {"mode": "inclusive"}), ("unknown", {"phase": "p0"}),
    ("tallied", {"state": "tallied", "total_u": 1}))}
done_ = lambda nid: (lambda b: b if "state" in b and "table" in b else None)(body(node(nid)))
got = {k: wait(lambda k=k: done_(v), 40) for k, v in ch.items() if k != "tallied"}
pick = lambda b, *ks: {k: (b or {}).get(k) for k in ks}
C.add("T1 11 min, base only -> 55000, 5000 a minute, table named", pick(got["plain"], "state", "minutes", "u_per_minute", "total_u", "table") ==
      {"state": "tallied", "minutes": 11, "u_per_minute": 5000, "total_u": 55000, "table": table}, got["plain"])
C.add("T1 11 min with the extra -> 91663", pick(got["extra"], "state", "u_per_minute", "total_u") == {"state": "tallied", "u_per_minute": 8333, "total_u": 91663}, got["extra"])
C.add("T2 none and 0 s: nothing, total 0", pick(got["absent"], "state", "total_u") == {"state": "nothing", "total_u": 0}
      and pick(got["zero"], "state", "total_u") == {"state": "nothing", "total_u": 0}, (got["absent"], got["zero"]))
C.add("T2 zero: tallied at 0", pick(got["inclusive"], "state", "total_u") == {"state": "tallied", "total_u": 0}, got["inclusive"])
C.add("T3 a value the table does not list: needs reconciliation, total 0", pick(got["unknown"], "state", "reason", "total_u") ==
      {"state": "needs reconciliation", "reason": "unknown phase", "total_u": 0}, got["unknown"])
rr = wait(lambda: [r for r in runs(a11) if r["body"]["state"] == "refused"], 20)
C.add("T4 an Entry already tallied is never tallied again: refused, its total unchanged", rr and body(node(ch["tallied"])).get("total_u") == 1 and "table" not in body(node(ch["tallied"])),
      [r["body"] for r in runs(a11)][:3])
pp, ptk = new_person("table writer")                             # a table a person wrote, readable by the automation: refused
fake = keyed("wt:%s:faketable" % NONCE, dict(TABLE, factors=[{"what": "base", "per_minute": 1}]), tok=ptk)
link(id11, fake, "see", tok=ptk)
a12, _ = automation("tally-fake", {"trigger": {"on": "create", "kind": "Entry2"}, "steps": [dict(TALLY, table=fake)]})
c2 = keyed("wt:%s:entry2" % NONCE, dict(USE, kind="Entry2"), inside=COLL)
r12 = wait(lambda: runs(a12), 30)
C.add("T5 a table a non-operator wrote is refused and nothing is written", r12 and r12[0]["body"]["state"] == "refused" and "state" not in body(node(c2)),
      [r["body"] for r in (r12 or [])])
# sum over a holder: the operator's group counts; a node a person made and linked never does
G = OPK("operator:group"); acct = keyed("wt:%s:holder" % NONCE, {"kind": "Holder"}, inside=COLL)
for i, amt in enumerate((2000, 5000)):
    cr = keyed("wt:%s:grant:%d" % (NONCE, i), {"kind": "Grant", "v": amt}, inside=COLL); link(cr, acct, 109)
mine = keyed("wt:%s:mygrant" % NONCE, {"kind": "Grant", "v": 1000000}, tok=ptk)
st_, rl = call("POST", "/v1/link", {"src": mine, "dst": acct, "kind": 109}, tok=ptk)
q = lambda tok=T, **kw: call("GET", "/v1/sum?" + "&".join("%s=%s" % (k, v) for k, v in dict(dict(node=acct, kind=109, field="v", group=G, dir="in", of="Grant"), **kw).items()), tok=tok)
s1 = q()
C.add("S1 sum over the holder's Grants counts the operator group's: 7000 from 2", s1[0] == 200 and s1[1]["sum"] == 7000 and s1[1]["counted"] == 2, (s1, st_, rl))
C.add("S1 a Grant a person made and linked to the holder is never summed", st_ not in (200, 201) or (s1[1]["sum"] == 7000), (st_, rl, s1))
s2 = q(tok=ptk); s3 = q(field="v-v"); s4 = q(kind="change")
C.add("S2 a caller who may not see the holder gets 404; a bad field or a grant kind is 400", s2[0] == 404 and s3[0] == 400 and s4[0] == 400, (s2, s3, s4))
# ---- K1..K7 (25 Nov 2026): a group's key space, a hop, a multiplied copy, only-when-newer, past, close per minute ---------------
LG = keyed("wt:%s:ledger" % NONCE, {"kind": "Group", "name": "ledger %s" % NONCE})     # the operator made it: core_in_group (a group is never filed)
link(OP, LG, "member")   # a ledger group has members, as the billing group does: a key-space node's change is the group's alone (37-space-keys,
                         # review), and the core keeps every node changeable by someone who can act, so a memberless group cannot hold it
def space_node(key, b):
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "key": key, "space": LG, "body": b, "as": "n"},
                                                {"op": "link", "src": "n", "dst": COLL, "kind": "in"}]}, tok=T)
    assert st == 200, (key, st, r); return r["results"][0]["id"]
SK = lambda k: key_id_space(LG, k)
acct2 = keyed("wt:%s:holder2" % NONCE, {"kind": "Holder"}, inside=COLL); link(LG, acct2, "change")
alias = space_node("outside:o_%s" % NONCE, {"kind": "Alias", "node": acct2})
C.add("K1 the operator, in the group, makes a node at a space key; its id is seedkeys.space_key_id", alias == SK("outside:o_%s" % NONCE), alias)
st_, r_ = call("POST", "/v1/batch", {"ops": [{"op": "node", "key": "outside:x", "space": LG, "body": {"kind": "Alias"}}]}, tok=ptk)
C.add("K1 a person outside the group is refused, nothing made", st_ == 403 and node(SK("outside:x")) is None, (st_, r_))
KC = lambda p, path, **kw: dict({"key": {"copy": path}, "space": LG, "prefix": p}, **kw)
O = "fact.body.data.object."
def member_auto(name, b):
    aid, idn = automation(name, b); link(idn, LG, "member"); return aid, idn
kc, _ = member_auto("k-grant", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
    "when": {"all": [{"path": "fact.body.type", "op": "eq", "value": "grant.created"}]},
    "steps": [{"action": "create", "in": COLL, "key": KC("grant", O + "id"),
               "body": {"kind": "LedgerGrant", "state": "available", "v": {"copy": O + "v", "times": 10000}}},
              {"action": "link", "src": KC("grant", O + "id"), "dst": KC("outside", O + "owner", via="node"), "kind": 109}]})
ks, _ = member_auto("k-status", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
    "when": {"all": [{"path": "fact.body.type", "op": "eq", "value": "status.updated"}]},
    "steps": [{"action": "set_field", "on": KC("outside", O + "owner", via="node"), "field": "status", "value": {"copy": O + "status"},
               "newer": {"field": "status_at", "value": {"copy": "fact.body.created"}}}]})
kx, _ = member_auto("k-expire", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
    "when": {"all": [{"path": "fact.body.type", "op": "eq", "value": "grant.updated"}, {"path": O + "expires_at", "op": "past"}]},
    "steps": [{"action": "set_field", "on": KC("grant", O + "id"), "field": "state", "value": "expired", "from": "available"},
              {"action": "unlink", "src": KC("grant", O + "id"), "dst": KC("outside", O + "owner", via="node"), "kind": 109}]})
TABLEM = keyed("wt:%s:tablem" % NONCE, {"kind": "Table", "unit": "u", "factors": [{"what": "base", "per_minute": 5000}, {"what": "extra", "per_minute": 3333}],
    "choose": {"inputs": {"mode": {"metered": "count", "inclusive": "zero"}},
               "uses": [{"factor": "base"}, {"factor": "extra", "when": {"source": ["own"], "outcome": ["ok"]}}]}}, inside=COLL)
kz, _ = member_auto("k-close", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
    "when": {"all": [{"path": "fact.body.type", "op": "eq", "value": "run.ended"}]},
    "steps": [{"action": "tally", "on": KC("run", "fact.body.run"), "table": TABLEM, "start": {"copy": "fact.body.start"}, "end": {"copy": "fact.body.end"},
               "inputs": {"mode": {"copy": "fact.body.mode"}, "source": {"copy": "fact.body.source"}, "outcome": {"copy": "fact.body.outcome"}}, "close": True}]})
time.sleep(3)
ev = [0]
def hook(b):
    ev[0] += 1; return fact(hc, {"kind": "hook", "connection": "stripe", "event_id": "evt_k%d_%s" % (ev[0], NONCE), "body": b}, "broker:stripe", tok=BT)
G1 = "g_1_%s" % NONCE; CUS = "o_%s" % NONCE
hook({"type": "grant.created", "data": {"object": {"id": G1, "owner": CUS, "v": 1000}}})
cr1 = wait(lambda: node(SK("grant:" + G1)), 40)
C.add("K2 a grant makes one node at grant:<id> in the group's space, 1000 x 10000, exactly", cr1 and body(cr1).get("v") == 10000000, cr1 and body(cr1))
C.add("K2 linked to the holder the outside alias points at (one hop)", wait(lambda: any(l["id"] == acct2 and l["kind"] == 109 for l in (node(SK("grant:" + G1)) or {}).get("links", [])), 20),
      (node(SK("grant:" + G1)) or {}).get("links"))
hook({"type": "grant.created", "data": {"object": {"id": G1, "owner": CUS, "v": 99}}}); time.sleep(6)
C.add("K2 the same grant again (another event id) changes nothing", body(node(SK("grant:" + G1))).get("v") == 10000000)
ksum = lambda: call("GET", "/v1/sum?node=%s&kind=109&field=v&group=%s&dir=in&of=LedgerGrant" % (acct2, LG), tok=T)
C.add("K2 core_sum counts it as the group's", (ksum()[1] or {}).get("sum") == 10000000, ksum())
G2 = "g_2_%s" % NONCE
hook({"type": "grant.created", "data": {"object": {"id": G2, "owner": CUS, "v": "12.5"}}})
rb = wait(lambda: [r for r in runs(kc) if r["body"]["state"] == "refused"], 30)
C.add("K3 a value that is not a whole number refuses the step; nothing made", rb and node(SK("grant:" + G2)) is None, [r["body"] for r in runs(kc)][:3])
for created, status in ((200, "active"), (100, "past_due")):
    hook({"type": "status.updated", "created": created, "data": {"object": {"owner": CUS, "status": status}}}); time.sleep(4)
a2 = wait(lambda: (lambda b: b if b.get("status_at") == 200 else None)(body(node(acct2))), 30)
C.add("K4 a status is set with its time; an older event changes nothing", a2 and a2.get("status") == "active", body(node(acct2)))
hook({"type": "status.updated", "created": 300, "data": {"object": {"owner": CUS, "status": "past_due"}}})
a3 = wait(lambda: (lambda b: b if b.get("status_at") == 300 else None)(body(node(acct2))), 30)
C.add("K4 a newer one sets it", a3 and a3.get("status") == "past_due", body(node(acct2)))
hook({"type": "grant.updated", "data": {"object": {"id": G1, "owner": CUS, "expires_at": 4102444800}}}); time.sleep(6)
C.add("K5 an expiry in the future changes nothing", body(node(SK("grant:" + G1))).get("state") == "available")
hook({"type": "grant.updated", "data": {"object": {"id": G1, "owner": CUS, "expires_at": 1000000000}}})
rv = wait(lambda: (lambda b: b if b.get("state") == "expired" else None)(body(node(SK("grant:" + G1)))), 30)
C.add("K5 an expiry in the past expires it and ends its link: the sum drops to 0", rv and wait(lambda: (ksum()[1] or {}).get("sum") == 0, 20), (body(node(SK("grant:" + G1))), ksum()))
run1 = space_node("run:session:%s" % NONCE, {"kind": "LedgerEntry", "state": "open", "total_u": 316654, "minutes": 38})
hook({"type": "run.ended", "run": "session:%s" % NONCE, "start": "2026-11-25T09:00:00Z", "end": "2026-11-25T09:37:10Z",
      "mode": "metered", "source": "own", "outcome": "none"})
cl = wait(lambda: (lambda b: b if b.get("state") == "closed" else None)(body(node(run1))), 30)
C.add("K6 close per minute: 38 min, extra not met -> 190000, state closed, from open", pick(cl, "state", "minutes", "u_per_minute", "total_u") ==
      {"state": "closed", "minutes": 38, "u_per_minute": 5000, "total_u": 190000}, cl)
rv1 = node(run1)["rev"]
hook({"type": "run.ended", "run": "session:%s" % NONCE, "start": "2026-11-25T09:00:00Z", "end": "2026-11-25T09:37:10Z",
      "mode": "metered", "source": "own", "outcome": "none"})
dn = wait(lambda: len([r for r in runs(kz) if r["body"]["state"] == "done"]) >= 2, 30)
C.add("K6 the same close delivered again writes nothing (done, revision unchanged)", dn and node(run1)["rev"] == rv1, (node(run1)["rev"], rv1, [r["body"] for r in runs(kz)][:3]))
run2 = space_node("run:session:r2%s" % NONCE, {"kind": "LedgerEntry", "state": "open", "total_u": 50000, "minutes": 6})
hook({"type": "run.ended", "run": "session:r2%s" % NONCE, "start": "2026-11-25T09:00:00Z", "end": "2026-11-25T09:05:10Z",
      "mode": "other", "source": "own", "outcome": "ok"})
rc2 = wait(lambda: (lambda b: b if b.get("reconcile") == "needs reconciliation" else None)(body(node(run2))), 30)
C.add("K6 a close that needs reconciliation keeps the target open with its open total (never lower)",
      rc2 and rc2.get("state") == "open" and rc2.get("total_u") == 50000, rc2 or body(node(run2)))
hook({"type": "run.ended", "run": "session:r2%s" % NONCE, "start": "2026-11-25T09:00:00Z", "end": "2026-11-25T09:05:10Z",
      "mode": "metered", "source": "own", "outcome": "ok"})
rc3 = wait(lambda: (lambda b: b if b.get("state") == "closed" else None)(body(node(run2))), 30)
C.add("K6 review fix #4: after a close that needed reconciliation, a correct close still lands (closed, not refused)",
      bool(rc3) and rc3.get("state") == "closed", rc3 or body(node(run2)))
hook({"type": "run.ended", "run": "session:%s" % NONCE, "start": "2026-11-25T09:00:00Z", "end": "2026-11-25T10:37:10Z",
      "mode": "metered", "source": "own", "outcome": "ok"})
rz = wait(lambda: [r for r in runs(kz) if r["body"]["state"] == "refused"], 30)
C.add("K6 a closed one is never reopened or tallied again: refused, total unchanged", rz and body(node(run1)).get("total_u") == 190000, [r["body"] for r in runs(kz)][:3])
kn, _ = automation("k-outsider", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
    "when": {"all": [{"path": "fact.body.type", "op": "eq", "value": "outsider.test"}]},
    "steps": [{"action": "create", "in": COLL, "key": KC("grant", "fact.body.id"), "body": {"kind": "LedgerGrant", "v": 1}}]})
time.sleep(3); hook({"type": "outsider.test", "id": "z_%s" % NONCE})
ro = wait(lambda: [r for r in runs(kn) if r["body"]["state"] in ("refused", "failed")], 30)
C.add("K7 an automation whose identity is not in the group may not make a node in its space", ro and node(SK("grant:z_%s" % NONCE)) is None, [r["body"] for r in runs(kn)][:2])
# ---- F1-F5: each_linked fans a step out over one link kind, only to what run_as may see and change ------
FC = keyed("wt:%s:fcard" % NONCE, {"kind": "FCard", "name": "fan-out card"}, inside=COLL)
fa = [keyed("wt:%s:fagent:%d" % (NONCE, i), {"kind": "Person", "agent": True, "name": "agent %d" % i}, inside=COLL) for i in range(2)]
fh = keyed("wt:%s:fhidden" % NONCE, {"kind": "Person", "agent": True, "name": "an agent run_as may not see"})
fs = keyed("wt:%s:fseeonly" % NONCE, {"kind": "Person", "agent": True, "name": "an agent run_as may only see"})
fn = keyed("wt:%s:fperson" % NONCE, {"kind": "Person", "name": "a person, not an agent"}, inside=COLL)
for x in fa + [fh, fs, fn]: link(FC, x, 114)
af, idf = automation("fanout", {"trigger": {"on": "fact", "kind": "FCard", "fact_kind": "finding"},
                                "steps": [{"action": "write_fact", "on": {"each_linked": {"to": "record", "link": 114, "direction": "out", "kind": "Person", "where": {"agent": True}}},
                                           "body": {"kind": "notice", "on": "finding", "text": {"copy": "fact.text"}}}]})
link(idf, fs, "see")
time.sleep(3)
fact(FC, {"kind": "finding", "rule": "R2", "text": "silent 40 min"}, "test")
rf = wait(lambda: runs(af), 60)
nf = lambda n: facts(n, lambda f: f["body"].get("kind") == "notice")
C.add("F1 each agent run_as may change got one notice, written as run_as, source automation:<id>, cause depth 1",
      rf and rf[0]["body"]["state"] == "done" and all(len(nf(x)) == 1 and nf(x)[0]["by"] == idf and nf(x)[0]["source"] == "automation:%s" % af for x in fa)
      and all((nf(x)[0]["body"].get("cause") or {}).get("depth") == 1 and nf(x)[0]["body"]["cause"].get("automation") == af for x in fa), (rf, [nf(x) for x in fa]))
C.add("F1 the notice copies the finding's text (plus the core's cause)", fa and nf(fa[0]) and {k: v for k, v in nf(fa[0])[0]["body"].items() if k != "cause"} == {"kind": "notice", "on": "finding", "text": "silent 40 min"}, nf(fa[0]) if fa else None)
C.add("F2 an agent run_as may not see is never reached (no notice, no error)", not nf(fh))
C.add("F3 an agent run_as may only see gets nothing; the others still got theirs; the item names it", not nf(fs) and rf and
      any(g["body"].get("op") == "fanout-skipped" and g["body"].get("node") == fs for g in facts(rf[0]["body"]["item"], lambda f: True)), rf)
C.add("F4 where agent true: a Person who is not an agent gets nothing", not nf(fn))
FB = keyed("wt:%s:fbig" % NONCE, {"kind": "FCard", "name": "51 agents"}, inside=COLL)
big = [keyed("wt:%s:fbig:%d" % (NONCE, i), {"kind": "Person", "agent": True}, inside=COLL) for i in range(51)]
for x in big: link(FB, x, 114)
fact(FB, {"kind": "finding", "rule": "R2", "text": "many"}, "test")
rf2 = wait(lambda: len(runs(af)) >= 2 and runs(af), 90)
C.add("F5 over 50 agents: 50 notices, the cap named on the item", rf2 and sum(1 for x in big if nf(x)) == 50 and
      any(g["body"].get("op") == "fanout-capped" for g in facts(rf2[0]["body"]["item"], lambda f: True)), (rf2, sum(1 for x in big if nf(x))))
fact(FC, {"kind": "finding", "rule": "R2", "text": "silent 40 min"}, "test")
rf3 = wait(lambda: len(runs(af)) >= 3 and runs(af), 60); time.sleep(3)
C.add("F6 each finding is one item: a second finding gives each agent exactly one more notice", rf3 and all(len(nf(x)) == 2 for x in fa), [len(nf(x)) for x in fa])

# ---- F7-F8 (2 Dec 2026, 3 Dec: no time): each_linked.items lets the rest of a capped step go on as new work items of the same
# automation (that step alone, and the require steps before it, from the link after the last one taken)
_iso = lambda d: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + d * 86400))
FT = keyed("wt:%s:ftime" % NONCE, {"kind": "FCard", "name": "time and items"}, inside=COLL)
tfut = [keyed("wt:%s:tfut:%d" % (NONCE, i), {"kind": "Task", "status": "open"}, inside=COLL) for i in range(120)]
for x in tfut: link(x, FT, 121)
at, idt = automation("fantime", {"trigger": {"on": "fact", "kind": "FCard", "fact_kind": "stopped"},
                                 "steps": [{"action": "write_fact", "on": FT, "body": {"kind": "seen"}},
                                           {"action": "require", "on": FT, "field": "kind", "value": "FCard"},
                                           {"action": "write_fact", "on": {"each_linked": {"to": "record", "link": 121, "direction": "in", "kind": "Task",
                                                                                           "where": {"status": "open"}, "items": 3}},
                                            "body": {"kind": "closed"}}]})
time.sleep(3)
fact(FT, {"kind": "stopped"}, "test")
cl = lambda n: len(facts(n, lambda f: f["body"].get("kind") == "closed"))
done = wait(lambda: len(runs(at)) >= 3 and sum(1 for x in tfut if cl(x)) == 120, 150, 2.0); time.sleep(3)
rt = runs(at)
C.add("F7 items: every one of the 120 linked nodes got exactly one fact (the filter never changes: the cursor alone moves on)",
      done and all(cl(x) == 1 for x in tfut), (sum(1 for x in tfut if cl(x)), max(cl(x) for x in tfut)))
C.add("F8 items 3: 120 nodes over 3 work items, all done (the require before it ran again in each), the first step ran once",
      len(rt) == 3 and all(r["body"]["state"] == "done" for r in rt) and len(facts(FT, lambda f: f["body"].get("kind") == "seen")) == 1,
      ([r["body"] for r in rt], len(facts(FT, lambda f: f["body"].get("kind") == "seen"))))
C.add("F8 the next items are named on the first (fanout-next) and keyed <trigger>/next-2-<n> (the fan-out is step 2, after the require)",
      rt and any(any(g["body"].get("op") == "fanout-next" and "/next-2-2" in str(g["body"].get("next")) for g in facts(r["body"]["item"], lambda f: True)) for r in rt), rt)



# ---- J1-J14: snapshot copies node bodies; put_copies puts them back, all or nothing; a node handed to a sealed automation is
# changed by nobody else; verify compares (core j). Each sealed automation's first run makes its identity self-held
# and is refused (it sees nothing yet); the operator then grants it what it reads and hands nodes over.
import hashlib
def sha(t): return hashlib.sha256(t.encode()).hexdigest()
SNAPS = keyed("wt:%s:snaps" % NONCE, {"kind": "Collection", "name": "snapshots %s" % NONCE})
def sealed_auto(name, trigger, steps):
    k = "wt:%s:auto:%s" % (NONCE, name); a = OPK(k); i = OPK("automation-identity:%s" % a)
    keyed(k, {"kind": "Automation", "name": name, "run_as": i, "scope": COLL, "trigger": trigger, "steps": steps})
    install(a); link(a, AUTOS, "in")                              # its identity is self-held (no lander may change it): the Setup holds the Automation
    return a, i                                                    # no identity written: the worker makes a sealed automation's itself
def ask(aid, on, body):
    k = len(runs(aid)); fact(on, body, "test")
    r = wait(lambda: len(runs(aid)) > k and runs(aid), 60); time.sleep(1)
    return r[0]["body"] if r else None
sa_, ids_ = sealed_auto("snapshot", {"on": "fact", "kind": "Set", "fact_kind": "request"},
                        [{"action": "snapshot", "list": {"of": "record", "field": "items"}, "kind": "Copy", "index_kind": "CopySet",
                          "key": {"copy": "fact.key"}, "in": SNAPS, "report": "record"}])
def a_set(name, items):
    """items: [(name, body text, target)] -> a Set node in COLL whose items name a source node each"""
    xs = []
    for i, (n, t, tg) in enumerate(items):
        src = keyed("wt:%s:src:%s:%d" % (NONCE, name, i), json.loads(t), inside=COLL)
        xs.append({"name": n, "node": src, "target": tg})
    return keyed("wt:%s:set:%s" % (NONCE, name), {"kind": "Set", "name": name, "items": xs}, inside=COLL)
JC1, JC2 = {"kind": "Spec", "name": "spec", "v": "1"}, {"kind": "Spec", "name": "spec", "v": "2", "fields": {"due": {}}}
DEF = keyed("wt:%s:def" % NONCE, {"kind": "Spec", "name": "spec", "v": "0"})
VIEW, VT = new_person("reader"); link(VIEW, DEF, "see"); link(OP, DEF, "see")
S1, S2 = a_set("j1", [("spec:one", json.dumps(JC1), DEF)]), a_set("j2", [("spec:one", json.dumps(JC2), DEF)])
time.sleep(3)
k0 = len(runs(sa_)); fact(S1, {"kind": "request", "key": "j1"}, "test"); time.sleep(8); n0 = len(runs(sa_)) - k0
g0 = [call("POST", "/v1/link", {"src": ids_, "dst": x, "kind": "change"}, tok=T)[0] for x in (COLL, SNAPS)]   # a link to a missing node is refused
C.add("J10 a sealed automation's identity is made when it is loaded (a grant to it is accepted); it sees nothing yet, so a trigger queues no run (worker identities)",
      n0 == 0 and all(x in (200, 201) for x in g0), (n0, g0))
f1 = ask(sa_, S1, {"kind": "request", "key": "j1"}); f2 = ask(sa_, S2, {"kind": "request", "key": "j2"})
IX1, IX2 = key_id(ids_, "j1"), key_id(ids_, "j2"); ix1 = node(IX1)
C.add("J10 snapshot: an index at the key under its identity, rev 1, in the collection, reported on the set",
      f1 and f1["state"] == "done" and f2 and f2["state"] == "done" and ix1 and ix1["by"] == ids_ and ix1["rev"] == 1
      and any(f["body"].get("kind") == "snapshot" and f["body"].get("index") == IX1 for f in facts(S1, lambda f: True)), (f1, f2, ix1 and ix1["body"][:300]))
cp1 = ix1 and node(body(ix1)["items"][0]["node"]); src1 = body(node(S1))["items"][0]["node"]
C.add("J10 snapshot: the copy holds the source body byte for byte and its sha256", cp1 and body(cp1)["body"] == node(src1)["body"] and body(cp1)["sha256"] == sha(node(src1)["body"]) and cp1["rev"] == 1, cp1 and cp1["body"][:300])
JB1, JB2 = node(src1)["body"], node(body(node(S2))["items"][0]["node"])["body"]
f3 = ask(sa_, S2, {"kind": "request", "key": "j1"})
C.add("J11 snapshot: an existing key is refused, nothing written", f3 and f3["state"] == "refused" and node(IX1)["rev"] == 1
      and any(f["body"].get("kind") == "snapshot_refused" for f in facts(S2, lambda f: True)), f3)
INST = keyed("wt:%s:target" % NONCE, {"kind": "Target", "name": "target"}, inside=COLL)
pa_, idp_ = sealed_auto("put", {"on": "fact", "kind": "Target", "fact_kind": "put"},
                        [{"action": "put_copies", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}])
def put(ix, aid=None):
    return ask(aid or pa_, INST, {"kind": "put", "index": ix})
time.sleep(3)
k0 = len(runs(pa_)); fact(INST, {"kind": "put", "index": IX1}, "test"); time.sleep(8); n0 = len(runs(pa_)) - k0
C.add("J1 a sealed automation's identity is made when it is loaded; it sees nothing yet, so its trigger queues no run and nothing is put (worker identities)", n0 == 0 and node(DEF, VT)["rev"] == 1, n0)
C.add("J1 the identity exists, and the operator cannot read it (only itself has a grant on it)", node(idp_) is None and call("POST", "/v1/link", {"src": idp_, "dst": COLL, "kind": "see"}, tok=T)[0] in (200, 201), node(idp_))
link(idp_, SNAPS, "see"); link(idp_, INST, "change")
jm = call("POST", "/v1/link", {"src": OP, "dst": idp_, "kind": "member"}, tok=T)
C.add("J1 the operator cannot join the sealed identity", jm[0] in (403, 404), jm)
jg = call("POST", "/v1/link", {"src": OP, "dst": idp_, "kind": "change"}, tok=T)
C.add("J1 the operator cannot grant itself change on the sealed identity", jg[0] in (403, 404), jg)
jt = call("GET", "/v1/whoami", tok=token(idp_)); jt2 = call("POST", "/v1/fact", {"node": DEF, "body": {"kind": "x"}, "source": "test"}, tok=token(idp_))
C.add("J1 a signed token naming the sealed identity is refused (401): only the worker acts as it", jt[0] == 401 and jt2[0] == 401, (jt, jt2))
link(idp_, DEF, "change")
eo = call("DELETE", "/v1/link", {"src": OP, "dst": DEF, "kind": "change"}, tok=T)
C.add("J2 hand-over: the operator ends its own change on the node", eo[0] == 200, eo)
r1 = put(IX1); d1 = node(DEF, VT)
C.add("J2 first put: done, the body is the copy byte for byte", r1 and r1["state"] == "done" and d1["body"] == JB1 and d1["rev"] == 2, (r1, d1 and d1["body"]))
ap = [f for f in d1["facts"] if isinstance(f["body"], dict) and f["body"].get("kind") == "put"]
C.add("J2 a put fact {copy, sha256, from_rev 1, to_rev 2}, by the sealed identity, source automation:<id>",
      len(ap) == 1 and {k: ap[0]["body"].get(k) for k in ("copy", "sha256", "from_rev", "to_rev")} == {"copy": body(ix1)["items"][0]["node"], "sha256": sha(JB1), "from_rev": 1, "to_rev": 2}
      and ap[0]["by"] == idp_ and ap[0]["source"] == "automation:%s" % pa_, ap)
pe = call("PUT", "/v1/node/%s" % DEF, {"rev": 2, "body": {"kind": "Spec", "name": "hand edit"}}, tok=T)
pf = fact(DEF, {"kind": "note"}, "test")
pg = call("POST", "/v1/link", {"src": OP, "dst": DEF, "kind": "change"}, tok=T)
pi = call("POST", "/v1/link", {"src": DEF, "dst": COLL, "kind": "in"}, tok=T)
pl = call("POST", "/v1/link", {"src": DEF, "dst": COLL, "kind": 120}, tok=T)
pv = call("PUT", "/v1/node/%s" % DEF, {"rev": 2, "body": {"kind": "Spec", "name": "reader edit"}}, tok=VT)
pb = call("POST", "/v1/batch", {"ops": [{"op": "edit", "id": DEF, "rev": 2, "set": {"name": "merge edit"}}]}, tok=T)
C.add("J3 the operator's token cannot edit the node (403)", pe[0] == 403, pe)
C.add("J3 the operator's token cannot add a fact, a change grant, an `in` or a link on it", pf[0] == 403 and pg[0] == 403 and pi[0] == 403 and pl[0] == 403, (pf, pg, pi, pl))
C.add("J3 a reader with see cannot edit it; a merge edit by the operator is refused too", pv[0] == 403 and pb[0] == 403, (pv, pb))
C.add("J3 the node is unchanged after every refusal", node(DEF, VT)["body"] == JB1 and node(DEF, VT)["rev"] == 2)
r2 = put(IX2); d2 = node(DEF, VT)
C.add("J4 the next snapshot goes on {from 2, to 3}", r2 and r2["state"] == "done" and d2["body"] == JB2 and d2["rev"] == 3, (r2, d2 and d2["body"]))
r2b = put(IX2)
C.add("J4 the same copies again change nothing", r2b and r2b["state"] == "done" and node(DEF, VT)["rev"] == 3, r2b)
# V1-V4 (26 Nov 2026) THE ONE WRITER TEST: `vouched` in a node answer (what the panel trusts for Types, templates and declarations)
# is server.vouches, the worker's Type test too: the operator, or the self-held identity of a CURRENT sealed automation; nobody else
C.add("V1 a node a sealed installer put (its self-held identity wrote the current revision) is vouched, for any reader",
      node(DEF, VT)["by"] == idp_ and node(DEF, VT)["vouched"] is True,node(DEF, VT) and {k: node(DEF, VT)[k] for k in ("by", "rev", "vouched")})
C.add("V1 a copy snapshot wrote (another sealed identity) is vouched", ix1["vouched"] is True and node(IX1)["vouched"] is True, ix1 and ix1.get("vouched"))
C.add("V2 a node the operator wrote is vouched", node(INST)["vouched"] is True)
VN = keyed("wt:%s:viewer-note" % NONCE, {"kind": "Spec", "name": "a reader's own"}, tok=VT)
C.add("V3 a node anyone else wrote is not vouched (the reader's own, read by itself and by the operator)",
      node(VN, VT)["vouched"] is False and (node(VN) is None or node(VN)["vouched"] is False), node(VN, VT) and node(VN, VT).get("vouched"))
edit(pa_, lambda b: dict(b, steps=[{"action": "set_field", "on": DEF, "field": "name", "value": "operator via automation"}]))
C.add("V4 once its automation is no longer sealed, what its identity wrote is no longer vouched (within 10 s)",
      wait(lambda: node(DEF, VT)["vouched"] is False, 30), node(DEF, VT) and node(DEF, VT).get("vouched"))
r5 = put(IX1)
C.add("J5 the sealed automation edited to set_field: refused, the node unchanged", r5 and r5["state"] == "refused" and node(DEF, VT)["body"] == JB2, r5)
edit(pa_, lambda b: dict(b, steps=[{"action": "put_copies", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}]))
r6 = put(IX1)
C.add("J6 back is the previous index", r6 and r6["state"] == "done" and node(DEF, VT)["body"] == JB1 and node(DEF, VT)["rev"] == 4, r6)
C.add("V4 sealed again: vouched again (within 10 s)", wait(lambda: node(DEF, VT)["vouched"] is True, 30), node(DEF, VT) and node(DEF, VT).get("vouched"))
hc = keyed("wt:%s:handcopy" % NONCE, {"kind": "Copy", "sha256": sha(JB2), "body": JB2}, inside=SNAPS)
hix = keyed("wt:%s:handindex" % NONCE, {"kind": "CopySet", "items": [{"name": "spec:one", "node": hc, "target": DEF}]}, inside=SNAPS)
r7 = put(hix)
C.add("J7 a copy the operator wrote by hand: refused, nothing written", r7 and r7["state"] == "refused" and node(DEF, VT)["rev"] == 4, r7)
edit(body(node(IX2))["items"][0]["node"], lambda b: dict(b, name="edited after the snapshot"))    # the operator has change on SNAPS
r7b = put(IX2)
C.add("J7 a copy edited after the snapshot: refused, nothing written", r7b and r7b["state"] == "refused" and node(DEF, VT)["rev"] == 4, r7b)
DEF2 = keyed("wt:%s:def2" % NONCE, {"kind": "Spec", "name": "spec 2"}); link(idp_, DEF2, "change")
S8 = a_set("j8", [("spec:one", json.dumps(JC1), DEF2)]); ask(sa_, S8, {"kind": "request", "key": "j8"})
r8 = put(key_id(ids_, "j8"))
C.add("J8 a target the operator still changes: refused (not handed over), nothing written", r8 and r8["state"] == "refused" and r8.get("reason") == "not handed over" and node(DEF2)["rev"] == 1, r8)
DEF3 = keyed("wt:%s:def3" % NONCE, {"kind": "Spec", "name": "spec 3"}, inside=COLL); link(idp_, DEF3, "change")
call("DELETE", "/v1/link", {"src": OP, "dst": DEF3, "kind": "change"}, tok=T)
S9 = a_set("j9", [("spec:one", json.dumps(JC1), DEF3)]); ask(sa_, S9, {"kind": "request", "key": "j9"})
r9 = put(key_id(ids_, "j9"))
C.add("J9 a target in a collection (whose holders would change it): refused, nothing written", r9 and r9["state"] == "refused" and r9.get("reason") == "not handed over" and node(DEF3)["rev"] == 1, r9)
# J12 several targets at once, then verify; J13 nobody else can make a put body drift
am_, idm_ = sealed_auto("put-all", {"on": "fact", "kind": "Target", "fact_kind": "put_all"},
                        [{"action": "put_copies", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"},
                         {"action": "verify", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}])
MA = keyed("wt:%s:member:a" % NONCE, {"kind": "Spec", "name": "a"}); MB = keyed("wt:%s:member:b" % NONCE, {"kind": "Note", "name": "b"})
S3 = a_set("j3", [("spec:a", json.dumps({"kind": "Spec", "name": "a", "v": 1}), MA), ("note:b", json.dumps({"kind": "Note", "name": "b", "v": 1}), MB)])
ask(sa_, S3, {"kind": "request", "key": "j3"}); IX3 = key_id(ids_, "j3")
m0 = ask(am_, INST, {"kind": "put_all", "index": IX3})
link(idm_, COLL, "see"); link(idm_, SNAPS, "see"); link(idm_, INST, "change")
for m in (MA, MB): link(idm_, m, "change"); link(OP, m, "see")
call("DELETE", "/v1/link", {"src": OP, "dst": MA, "kind": "change"}, tok=T)
m1 = ask(am_, INST, {"kind": "put_all", "index": IX3})
C.add("J12 one target not handed over: nothing is put, the refusal reported",
      m1 and m1["state"] == "refused" and node(MA)["rev"] == 1 and any(f["body"].get("kind") == "put_refused" for f in facts(INST, lambda f: True)), m1)
call("DELETE", "/v1/link", {"src": OP, "dst": MB, "kind": "change"}, tok=T)
m2 = ask(am_, INST, {"kind": "put_all", "index": IX3})
CA = node(body(node(S3))["items"][0]["node"])["body"]; CB = node(body(node(S3))["items"][1]["node"])["body"]
C.add("J12 every target written in one run, then verified", m2 and m2["state"] == "done" and node(MA)["body"] == CA and node(MB)["body"] == CB
      and any(f["body"].get("kind") == "verified" and f["body"].get("count") == 2 for f in facts(INST, lambda f: True)), m2)
C.add("J13 nobody else can make a put body drift: the operator's edit is refused",
      call("PUT", "/v1/node/%s" % MA, {"rev": node(MA)["rev"], "body": {"kind": "Spec", "name": "drifted"}}, tok=T)[0] == 403 and node(MA)["body"] == CA)
# J14 the hot cycle: one request fact -> snapshot -> its report fact triggers
# put_copies of every item (one write) -> verify, at Software 0.1.0's size (9 nodes, ~470 KB), with no deploy; under 2 minutes
SIZES = [("setup:software", "Setup", 73996), ("template:page/Feature", "Template", 100880), ("template:page/Program", "Template", 100880),
         ("template:page/Sprint", "Template", 100879), ("type:Agent", "Type", 5326), ("type:Card", "Type", 57591), ("type:Feature", "Type", 8202),
         ("type:Request", "Type", 13413), ("type:Sprint", "Type", 7963)]
def sized(kind, key, n, v):
    b = {"kind": kind, "name": key, "v": v, "pad": ""}; b["pad"] = "x" * max(0, n - len(json.dumps(b, separators=(",", ":"))))
    return json.dumps(b, separators=(",", ":"))
ah_, idh_ = sealed_auto("hot", {"on": "fact", "kind": "Set", "fact_kind": "snapshot"},
                        [{"action": "put_copies", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"},
                         {"action": "verify", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}])
HM = [keyed("wt:%s:hot:target:%d" % (NONCE, i), {"kind": k, "name": key}) for i, (key, k, n) in enumerate(SIZES)]
SH = a_set("hot", [(key, sized(k, key, n, 1), HM[i]) for i, (key, k, n) in enumerate(SIZES)])
time.sleep(3)
ask(ah_, SH, {"kind": "snapshot", "index": IX3})                      # its first run makes its identity
link(idh_, COLL, "change"); link(idh_, SNAPS, "see")
for m in HM: link(idh_, m, "change"); link(OP, m, "see"); call("DELETE", "/v1/link", {"src": OP, "dst": m, "kind": "change"}, tok=T)
t0 = time.time()
fact(SH, {"kind": "request", "key": "hot-1"}, "test")
hv = wait(lambda: [f for f in facts(SH, lambda f: f["body"].get("kind") in ("verified", "drift"))], 150, 0.5)
dt = time.time() - t0
C.add("J14 hot cycle at Software 0.1.0's size: request -> snapshot -> put 9 nodes -> verified in %.1f s (under 120 s), no deploy" % dt,
      hv and {k: v for k, v in hv[0]["body"].items() if k != "cause"} == {"kind": "verified", "count": 9} and dt < 120
      and all(node(m)["body"] == node(x["node"])["body"] for m, x in zip(HM, body(node(SH))["items"])), (dt, hv, runs(ah_)[:2]))
print("  timing: J14 hot cycle %.1f s" % dt, flush=True)

# ---- W9, W10: web is removed: no setup declares a web.route, so every /api/* route answers 404, signed in and out ----------
cookie = {"Cookie": "vx_dev_session=%s" % token(fid(2))}
for m, p in (("GET", "/api/auth/session"), ("GET", "/api/stripe/bot-balance"), ("POST", "/api/stripe/topup"), ("GET", "/api/account/spend-cap")):
    so = req(m, client.API + p); si = req(m, WEB + p, headers=cookie)
    C.add("W9 %s %s -> 404 signed in and out (nothing declared)" % (m, p), so[0] == 404 and si[0] == 404, (so, si))

# ---- L1, L2: the limits are the operator's Limits record (step 54 NODATA, limits.py): the worker reads every limit from it each tick ----
try:
  limits(chain_work_per_minute=1)
  time.sleep(62)                                                   # what the operator queued in the last minute has left the count
  cap_, _ = automation("cap", {"trigger": {"on": "create", "kind": "CapK"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "capped"}}]})
  for i in range(3): keyed("wt:%s:capk%d" % (NONCE, i), {"kind": "CapK", "n": i}, inside=COLL)
  rc = wait(lambda: len(runs(cap_)) >= 3 and runs(cap_), 60)
  C.add("L2 one starter's writes past chain_work_per_minute 1: one item ran, the others refused with the word cap",
        rc and sum(r["body"]["state"] == "done" for r in rc) == 1 and sum(r["body"].get("reason") == "cap" for r in rc) == 2, [r["body"] for r in rc or []])
finally:
  limits()                                                         # back to the seeded record

# ---- only an Automation whose identity a live Setup holds runs; the worker never ends one ----
PK = "held %s" % NONCE
def held_auto(name):                                              # its identity first (a Setup can hold it), then the automation
    key = "wt:%s:auto:%s" % (NONCE, name); aid = OPK(key); idn = OPK("automation-identity:%s" % aid)
    keyed("automation-identity:%s" % aid, {"kind": "Identity", "automation": aid}); link(idn, COLL, "change")
    return aid, idn, lambda: keyed(key, {"kind": "Automation", "name": name, "run_as": idn, "scope": COLL, "trigger": {"on": "create", "kind": "HeldK"},
                                          "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "held_" + name}}]}, inside=AUTOS)
a_un, i_un, file_un = held_auto("uninstalled")
a_li, i_li, file_li = held_auto("installed")
land(PK, 1, [i_li])                                               # install v1: it holds a_li's identity, not a_un's
file_un(); file_li()
time.sleep(4)
r1 = keyed("wt:%s:held:r1" % NONCE, {"kind": "HeldK", "n": 1}, inside=COLL)
done_ = lambda aid: [r for r in runs(aid) if r["body"]["state"] == "done"]
C.add("an installed Automation runs: the live v1 holds its identity, its step wrote on the record",
      wait(lambda: done_(a_li) and facts(r1, lambda f: f["body"].get("kind") == "held_installed"), 60), [r["body"] for r in runs(a_li)])
time.sleep(3)
C.add("an Automation no Setup holds does not run: no done run, nothing written, exactly one refused run with the word «not installed»",
      not done_(a_un) and not facts(r1, lambda f: f["body"].get("kind") == "held_uninstalled")
      and [r["body"].get("reason") for r in runs(a_un)] == ["not installed"], [r["body"] for r in runs(a_un)])
land(PK, 2, [])                                                   # reinstall: v2 no longer holds a_li's identity
C.add("reinstalling without it stops it: one refused run with the word «not installed»",
      wait(lambda: [r for r in runs(a_li) if r["body"].get("reason") == "not installed"], 60), [r["body"] for r in runs(a_li)])
k = len(done_(a_li))
r2 = keyed("wt:%s:held:r2" % NONCE, {"kind": "HeldK", "n": 2}, inside=COLL)
time.sleep(8)
C.add("after the reinstall it no longer runs: no new done run, nothing written on a new record",
      len(done_(a_li)) == k and not facts(r2, lambda f: f["body"].get("kind") in ("held_installed", "held_uninstalled")), [r["body"] for r in runs(a_li)])
C.add("the worker never ends an automation (pkg sync's reviewed batch does): both stay, not ended, with what they wrote",
      not (node(a_li) or {}).get("ended") and not (node(a_un) or {}).get("ended") and bool(facts(r1, lambda f: f["body"].get("kind") == "held_installed")))

# a package's automation is filed `in` its Setup (pkg install), never in worker:automations: the worker runs it once that Setup is live
a_pk, i_pk, _ = held_auto("packaged")                             # pkg install: the Setup, its automation filed `in` it and the landing, one batch
st, r = call("POST", "/v1/batch", {"ops": [{"op": "install"},
    {"op": "node", "key": "wt:%s:setup:pkg" % NONCE, "body": {"kind": "Setup", "name": PK + " pkg", "version": 1, "holds": [i_pk]}, "as": "s"},
    {"op": "node", "key": "wt:%s:auto:packaged" % NONCE, "as": "a", "body": {"kind": "Automation", "name": "packaged", "run_as": i_pk, "scope": COLL,
        "trigger": {"on": "create", "kind": "HeldK"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "held_packaged"}}]}},
    {"op": "link", "src": "a", "dst": "s", "kind": "in"}, {"op": "link", "src": ALL, "dst": "s", "kind": 110},
    {"op": "link", "src": OPK("core:worker"), "dst": "s", "kind": "change"}]}, tok=T)   # the worker records its runs on what the Setup files
assert st == 200, (st, r)
su_pk = OPK("wt:%s:setup:pkg" % NONCE)
time.sleep(4)
r3 = keyed("wt:%s:held:r3" % NONCE, {"kind": "HeldK", "n": 3}, inside=COLL)
C.add("a package's Automation filed only in its live Setup (not in worker:automations) runs",
      wait(lambda: done_(a_pk) and facts(r3, lambda f: f["body"].get("kind") == "held_packaged"), 60),
      {"runs": [r["body"] for r in runs(a_pk)], "auto": node(a_pk), "setup_in": call("GET", "/v1/walk?node=%s&kind=in&dir=in&depth=1" % su_pk, tok=T),
       "health": call("GET", "/healthz", tok=T)})
# the Setup ends (pkg sync's reviewed batch): the automations it filed drop out at the next load and never run again
st, r = call("POST", "/v1/batch", {"ops": [{"op": "install"}, {"op": "end", "id": su_pk, "reason": "uninstalled"}]}, tok=T)
C.add("the package's Setup ends (an install batch)", st == 200, (st, r))
time.sleep(4)
k = len(done_(a_pk))
r4 = keyed("wt:%s:held:r4" % NONCE, {"kind": "HeldK", "n": 4}, inside=COLL)
time.sleep(8)
C.add("after its Setup ended, the package's Automation no longer runs: no new done run, nothing written on a new record",
      len(done_(a_pk)) == k and not facts(r4, lambda f: f["body"].get("kind") == "held_packaged"), [r["body"] for r in runs(a_pk)])
setting("worker_on", False)
C.done("worker_test")
