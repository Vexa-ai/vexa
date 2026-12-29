"""One judge: the database alone decides who files, shares and installs, and the API says its no in words (no database text, no id).
Real API process, invented people at example.test; the rows 1-16 of one-judge.md (an open connector token or cookie: class open; an
operator member's connector: class connector; a plain bearer: class plain).  PY=... core/tests/run --only <this file>"""
import json, os, re, secrets, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "..")))
import lib

NAME = "door_one_judge"
CO, O, B, R, BI, PL = (lib.fid(n) for n in (9301, 9302, 9304, 9305, 9306, 9307))   # connector member, open, holder, reader, connections, plain
TMP = tempfile.mkdtemp(prefix="one-judge-"); open(os.path.join(TMP, "cs"), "w").write("invented\n"); open(os.path.join(TMP, "sk"), "wb").write(os.urandom(32))
ENV = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.example.test", "BRAIN_GOOGLE_SECRET_FILE": os.path.join(TMP, "cs"), "BRAIN_SESSION_KEY_FILE": os.path.join(TMP, "sk"),
       "BRAIN_OPEN_SIGNIN": "1", "PANEL_ORIGIN": "http://localhost", "BRAIN_GOOGLE_STEPUP": CO}
os.environ.update(ENV)
from core.api.oauth import auth, tokens as auth_tokens
from core.api.signin import config, sealed_values
SCFG = config.configure(ENV); MCFG = auth.configure(SCFG, {})
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
OPEN_OUT = "an open person shares, joins and files only within its own (itself and its own group)"


def tok(p):
    return "vxa." + auth_tokens.seal(MCFG, "at", {"p": p, "e": "p%s@example.test" % p[-4:], "hd": None, "k": None, "c": "cid", "aud": MCFG["resource"],
                                                 "gi": secrets.token_urlsafe(12), "x": int(time.time()) + 600, "s": secrets.token_urlsafe(12), "m": "c", "u": "s" + p[-4:]})


def cookie(p):
    now = int(time.time())
    v = sealed_values.seal(SCFG["k_session"], {"g": SCFG["gen"], "p": p, "e": "p%s@example.test" % p[-4:], "hd": None, "m": "c", "a": now, "x": now + 3600,
                                               "s": secrets.token_urlsafe(12), "u": "s" + p[-4:]})
    return {"Cookie": "%s=%s" % (SCFG["session_cookie"], v), "Origin": "http://localhost", "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}


C = lib.Promises()
with lib.Api(NAME) as api:
    w = lib.World(NAME, lib.connect(NAME), lib.app_conn(NAME))
    OP = api.operator
    G = w.run(OP, "SELECT core_key_id('operator:group')::text")[0][0]
    for pid in (CO, O, B, R, BI, PL): w.run(pid, "SELECT core_node_self(%s)", (json.dumps({"kind": "Person"}),))
    for pid in (CO, O):   # each open person's node budget, as sign-in writes it (signin/new_account.py budget_nodes)
        assert api.call("POST", "/v1/batch", {"ops": [{"op": "node", "key": "node-budget:" + pid, "body": {"kind": "Budget", "of": pid}, "as": "b"}, {"op": "link", "src": pid, "dst": "b", "kind": "see"},
                        {"op": "fact", "node": "b", "body": {"meter": "nodes", "limit": 1000}, "source": "signin"}]}, tok=api.token(OP))[0] == 200
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400))
    w.must(CO, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (CO, json.dumps({"consent": "member", "group": G, "until": until})))
    w.run(OP, "SELECT core_member_add(%s, %s)", (CO, G))
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', %s::jsonb) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (json.dumps(BI),))
    mk = lambda who, n, kind="Collection": str(w.run(who, "SELECT core_node_new(%s)", (json.dumps({"kind": kind, "name": n}),))[0][0])
    OWN, SH, CONN, SEEN, PUB = mk(O, "own"), mk(B, "shared"), mk(B, "connections hold"), mk(B, "see only"), mk(OP, "everyone sees")
    for d, p in ((d, p) for d in (SH, CONN) for p in (O, CO, PL)): w.link(B, p, d, 3)
    w.link(B, R, SH, 2); w.link(B, BI, CONN, 2); w.link(B, O, SEEN, 2)
    for p in (O, CO, PL): w.link(OP, p, PUB, 3)
    w.link(OP, lib.ALL, PUB, 2)
    BG = mk(B, "Bo's group", "Group"); w.link(B, B, BG, 1)
    TK = {"connector": tok(CO), "open": tok(O), "plain": api.token(PL)}
    for t in (TK["connector"], TK["open"]): api.mcp(t, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})

    def batch(cls, ops, i=7):
        """-> (status, error text or None): /mcp's batch tool for a connector token, /v1/batch for a plain bearer"""
        if cls == "plain":
            st, a = api.call("POST", "/v1/batch", {"ops": ops}, tok=TK[cls])
            return st, (a or {}).get("error") if st != 200 else None
        st, a = api.mcp(TK[cls], "tools/call", {"name": "batch", "arguments": {"ops": ops}}, i)
        r = (a or {}).get("result") or {}
        if r and not r.get("isError"): return 200, None
        try: body = json.loads(r["content"][0]["text"])
        except Exception: return st, json.dumps(a)[:200]
        return body.get("status"), body.get("error")

    readable = lambda txt: isinstance(txt, str) and not UUID.search(txt) and not txt.startswith("caller ")
    files = lambda cls, d: batch(cls, [{"op": "node", "body": {"kind": "Note"}, "as": "t"}, {"op": "link", "src": "t", "dst": d, "kind": "in"}])
    gives = lambda cls, k: batch(cls, [{"op": "node", "body": {"kind": "Note"}, "as": "t"}, {"op": "link", "src": R, "dst": "t", "kind": k}])
    facts = lambda d: w.one("SELECT count(*) FROM fact WHERE source = 'connector' AND body->>'into' = %s", (d,))

    def row(n, what, got, want, text=None):
        (st, err) = got; ok = st == want and (want == 200 or readable(err)) and (text is None or err == text)
        C.add("%s %s: %s%s" % (n, what, want, "" if want == 200 else ", in words without an id"), ok, got)

    row(1, "open files into its own collection", files("open", OWN), 200)
    row(2, "open files into a shared collection it was given change on", files("open", SH), 403, OPEN_OUT)
    row(3, "open files into one the connections identity holds", files("open", CONN), 403, OPEN_OUT)
    row(4, "open files into one it only sees", files("open", SEEN), 403)
    for n, cls in (("5a", "open"), ("5b", "connector"), ("5c", "plain")): row(n, "%s files into one everyone sees" % cls, files(cls, PUB), 403)
    row(6, "an operator member's connector files into a shared collection", files("connector", SH), 200)
    C.add("6 its filing leaves the fact with source connector", facts(SH) == 1, facts(SH))   # 7: none for a refused one
    row(7, "a connector files into one the connections identity holds", files("connector", CONN), 403, OPEN_OUT)
    row(8, "plain files into a shared collection", files("plain", SH), 200)
    row(9, "plain files into one the connections identity holds", files("plain", CONN), 200)
    for n, cls, k, want in ((10, c, k, 403) for c in ("open", "connector") for k in ("see", "change")): row(n, "%s gives %s on its own record to another" % (cls, k), gives(cls, k), want)
    for k in ("see", "change"): row(11, "plain gives %s on its own record to another" % k, gives("plain", k), 200)
    C.add("7 only the connector's one filing left a connector fact", w.one("SELECT count(*) FROM fact WHERE source = 'connector'") == 1)

    grp = {}
    for cls, me in (("plain", PL), ("open", O)):
        batch(cls, [{"op": "node", "body": {"kind": "Group", "name": "own"}, "as": "g"}, {"op": "link", "src": me, "dst": "g", "kind": "member"}])
        grp[cls] = w.one("SELECT n.id::text FROM node n JOIN link l ON l.dst = n.id AND l.kind = 1 WHERE l.src = %s AND n.body::jsonb->>'kind' = 'Group' ORDER BY n.id DESC LIMIT 1",
                         (me,))
    look = lambda g, nm: {"releases": [lib.release(nm, seen_by=g)], "dry_run": True, "at": g}
    st, a = api.call("POST", "/v1/apply", look(grp["plain"], "Pkpl"), tok=TK["plain"])
    C.add("12 plain puts a package in force in the group it made (a look): 200", st == 200, (st, a))
    st, a = api.call("POST", "/v1/apply", look(grp["open"], "Pkop"), headers=cookie(O))
    C.add("13 an open person's cookie at the group it made: 403, in words", st == 403 and readable((a or {}).get("error")), (st, a))
    C.add("14 a connector token at /v1/apply: 401", api.call("POST", "/v1/apply", look(grp["open"], "Pkct"), tok=TK["open"])[0] == 401)
    st, a = api.call("POST", "/v1/apply", {"releases": [lib.release("Pkall")], "dry_run": True}, tok=TK["plain"])
    C.add("15 plain at \"all\": 403, in words", st == 403 and readable((a or {}).get("error")), (st, a))
    st, err = batch("open", [{"op": "node", "space": BG, "key": "mine", "body": {"kind": "Note"}}])
    C.add("16 open makes a record in another's key space: refused, in words", st in (403, 404) and readable(err), (st, err))
C.done("one judge: the database decides, the API says it in words")
