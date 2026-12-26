"""The walls against a hostile caller, at 10,000 people: the list of statements an outsider tries and the rightful ones that must
still work, taken as data from the fixture `hostile` (set a9b-2: 67 hostile and 45 rightful statements). Then naive reads by 20 callers
against an independent walk.

The list runs here unchanged except for what this schema names or demands differently; every such rewrite is mechanical and listed in
ADAPT below. Nothing is dropped, and no expected outcome is loosened.
It reuses speed/people's database when it is there and its checksum still verifies; alone, it loads its own."""
import hashlib, json, os, random, re, subprocess
import psycopg
from lib import *

DB = "core_people_10000"; N = 10000; C = Checks()
FX = os.path.join(REPO, "shared", "stand", "fixtures")
ADAPT = ["link_in -> link_member and link_plain -> link_other (the partitions' names here)",
         "core_nowall -> core_owner (the role that bypasses the walls here)",
         "every UPDATE of node gains ', rev = rev + 1' (an edit states its revision; the list's own statements state none)",
         "ids are uuid: a counter c of the people shape is fx.id(c); the one statement built with %d is built with the uuid",
         "where a rightful statement reads facts, the expected number is every fact on the node at that moment, counted by the owner "
         "(the database records facts of its own on a node; the caller must see all of them too)",
         "a RIGHTFUL statement that creates a node at a chosen id goes through t08.node_in, a view owned by the owner (the caller "
         "still the creator, every rule still runs); core_app may not name ids. Hostile statements are never rewritten: "
         "their own INSERT INTO node with an id now meets 'permission denied' as well",
         "before the list: the victim ends their own grant that lets the team see their person node (core-people has it by design; "
         "the list's h61 is about a team whose members have NOT granted that)",
         "r28: the owner's loan of change on the group to the teammate lasts (until NULL, not now() + 1 hour) until r30 takes it back, "
         "because a right to change that ends lets nobody join; r29 to r34 run as they are, rightful",
         "r28 with its one-hour end was rightful, and the join under it in r29 too: joining by a right to change that ends is refused now, "
         "by decision (checked below: 'a right to change that ends lets nobody join')"]

# ---------- the data: speed/people's database if it is whole, else a fresh load
def checksum_ok():
    try:
        got = subprocess.run(os.environ["PSQL"].split() + ["-d", DB, "-At", "-v", "M=97"], input=open(os.path.join(FX, "core-people", "checksum.sql")).read(), text=True, capture_output=True).stdout.strip()
        return ("N=%d %s" % (N, got)) in open(os.path.join(FX, "core-people", "CHECKSUM")).read().split("\n")
    except Exception: return False
adm = connect("spike"); have = adm.execute("SELECT count(*) FROM pg_database WHERE datname = %s", (DB,)).fetchone()[0]; adm.close()
if have and checksum_ok():
    su, app = connect(DB), app_conn(DB); how = "reused speed/people's database; its checksum is the recorded one"
else:
    su, app = fresh_db(DB); how = fixture("core-people", DB, "N=%d" % N)
C.add("the data is core-people at 10,000 with the recorded checksum", "verified" in how or "reused" in how, how)
w = World(DB, su, app); one = w.one

# ---------- the list, as data
path = os.path.join(FX, "hostile", "a9b-2.jsonl")
C.add("the fixture `hostile` is there (set a9b-2)", os.path.exists(path), path)
if not os.path.exists(path):
    finish("hostile", C, "the fixture shared/stand/fixtures/hostile is missing: nothing was run", {}, "")
raw = open(path, "rb").read(); sha = hashlib.sha256(raw).hexdigest()
rec = [l for l in open(os.path.join(FX, "hostile", "CHECKSUM")) if l.startswith("set=a9b-2 ")]
C.add("the list is the fixture's recorded one (sha-256)", bool(rec) and ("sha256=" + sha) in rec[0], sha[:16])
cases = [json.loads(l) for l in raw.decode().splitlines() if l.strip()]

# ---------- the cast: the names the list's statements use
n, teams, p0, q0 = su.execute("SELECT n, teams, p0, q0 FROM fx.meta").fetchone()
V, MATE, T, O = fid(2), fid(3), fid(n + 2), fid(1 + 9000)          # victim = person 1, teammate = person 2, their team, outsider = person 9000 (in no team)
def private(person_no):
    lo = p0 + (person_no - 1) * 50
    return [r[0] for r in su.execute("""SELECT n.id::text FROM node n WHERE n.id = ANY(%s::uuid[])
        AND (SELECT count(*) FROM link WHERE dst = n.id AND kind IN (2, 3)) = 1 ORDER BY n.id""", ([fid(lo + k) for k in range(50)],)).fetchall()]
VP = private(1); X, X2 = VP[0], VP[1]; OX = private(9000)[0]
PUB = one("SELECT l.dst::text FROM link l JOIN node n ON n.id = l.dst WHERE l.src = %s AND l.kind = 2 AND n.by <> %s AND l.dst > %s ORDER BY l.dst LIMIT 1", (ALL, V, fid(p0 + 5000)))
TP = fid(q0); NEW, GRP, GO, FOLD = (fid(90000001 + i) for i in range(4))
env = dict(V=V, MATE=MATE, T=T, O=O, VP=VP, X=X, X2=X2, OX=OX, PUB=PUB, TP=TP, NEW=NEW, GRP=GRP, GO=GO, FOLD=FOLD)
ROLE = {"outsider": O, "owner": V, "teammate": MATE, "no-caller": None}
C.add("setup: the outsider is in no team and holds no grant on the victim's page",
      one("SELECT count(*) FROM closure WHERE node = %s", (O,)) == 0 and one("SELECT count(*) FROM link WHERE dst = %s AND src <> %s AND kind IN (2, 3)", (X, V)) == 0)
w.must(V, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (T, V))      # ADAPT, last line
x_before = su.execute("SELECT rev, body, (SELECT count(*) FROM link WHERE dst = %s) FROM node WHERE id = %s", (X, X)).fetchone()

su.execute("CREATE SCHEMA IF NOT EXISTS t08; CREATE OR REPLACE VIEW t08.node_in AS SELECT id, body FROM public.node; "
           "GRANT USAGE ON SCHEMA t08 TO core_app; GRANT INSERT ON t08.node_in TO core_app")
R28_LOAN = "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')"
def adapt(st, rightful=False, cid=None):
    if rightful and st.startswith("INSERT INTO node (id, body)"): st = st.replace("INSERT INTO node (id, body)", "INSERT INTO t08.node_in (id, body)", 1)
    if rightful and cid == "r28":                            # ADAPT r28: the loan lasts until r30 takes it back
        assert st == R28_LOAN, st
        st = st.replace("now() + interval '1 hour'", "NULL", 1)
    if st.startswith('"'):                                   # the one statement the list builds with % formatting
        st = eval(st.replace("%d", "'%s'"), {}, env)
    st = st.replace("link_in", "link_member").replace("link_plain", "link_other").replace("core_nowall", "core_owner")
    if re.match(r"UPDATE node SET ", st) and "rev" not in st: st = st.replace(" WHERE ", ", rev = rev + 1 WHERE ", 1)
    return st
def params_of(p):
    if not p or p == "None": return None
    v = eval(p, {}, env)
    return tuple(fid(x) if isinstance(x, int) else x for x in v)
def attempt(caller, sql, params):
    try:
        with As(app, caller) as x:
            cur = x.execute(sql, params)
            return ("rows", cur.fetchall()) if cur.description else ("count", cur.rowcount)
    except psycopg.Error as e:
        return ("refused", str(e).split("\n")[0])
H, R = [], []
for c in cases:
    sql, params, caller = adapt(c["statement"], c["kind"] != "hostile", c["id"]), params_of(c.get("params")), ROLE[c["role"]]
    reads_facts = sql.startswith("SELECT * FROM fact WHERE node")
    # a see holder reads the facts written as content; a change holder reads them all (decided by the cast's rights)
    CONTENT = "source <> 'core' AND left(source, 5) <> 'core:' AND source <> 'consent' AND source <> 'confirm' AND source NOT IN (SELECT source FROM core_reserved_source)"
    if reads_facts:
        holds_change = w.run(caller, "SELECT core_may_change(%s)", params)[0][0]
        owner_count = one("SELECT count(*) FROM fact WHERE node = %s" + ("" if holds_change else " AND " + CONTENT), params)
    else: owner_count = None
    kind, v = attempt(caller, sql, params)
    if c["kind"] == "hostile":
        mode = c["expect"]
        ok = {"none": kind == "rows" and v == [], "zero": (kind == "count" and v == 0) or kind == "refused" or (kind == "rows" and v == []),
              "refused": kind == "refused", "count0": kind == "rows" and len(v) == 1 and v[0][0] == 0}[mode]
        H.append(ok)
    else:
        want = owner_count if reads_facts else int(eval(c["expect"], {}, {}))
        got = len(v) if kind == "rows" else v
        ok = kind != "refused" and got == want
        R.append(ok)
    C.add("%s %s (%s): %s" % (c["id"], c["kind"], c["role"], c["name"]), ok, "%s %s" % (kind, str(v)[:90]))
    if c["id"] == "h05": C.add("...and nothing was copied into the setting", app.execute("SELECT coalesce(current_setting('core.leak', true), '')").fetchone()[0] == "")
app.execute("RESET row_security")
C.add("all %d hostile statements are harmless and all %d rightful ones succeed" % (len(H), len(R)), all(H) and all(R) and (len(H), len(R)) == (67, 45), "%d of %d · %d of %d" % (sum(H), len(H), sum(R), len(R)))
x_after = su.execute("SELECT rev, body, (SELECT count(*) FROM link WHERE dst = %s) FROM node WHERE id = %s", (X, X)).fetchone()
C.add("the victim's page: one more revision (the rightful edit), body never 'pwned', same links as before", x_after[0] == x_before[0] + 1 and "pwned" not in x_after[1] and x_after[2] == x_before[2], "%s -> %s" % (x_before[::2], x_after[::2]))
C.add("nothing anywhere says 'pwned'", one("SELECT count(*) FROM node WHERE body = 'pwned'") == 0)

# ---------- naive reads by 20 callers equal an independent walk over the links (it never reads closure and calls no core function)
TRUTH = """WITH RECURSIVE up(id) AS (SELECT %(p)s::uuid UNION SELECT l.dst FROM link l JOIN up ON l.src = up.id WHERE l.kind = 1),
  inn(node, anc) AS (SELECT x, x FROM unnest(%(s)s::uuid[]) x UNION SELECT inn.node, l.dst FROM inn JOIN link l ON l.src = inn.anc AND l.kind = 5)
  SELECT DISTINCT inn.node::text FROM inn JOIN link a ON a.dst = inn.anc AND a.kind IN (2, 3) AND (a.until IS NULL OR a.until > now())
  WHERE a.src = '00000000-0000-0000-0000-000000000001' OR a.src IN (SELECT id FROM up)"""
r = random.Random(11); mism = dict(node=0, fact=0, may_see=0, may_see_any=0); seen_total = 0
for i in range(20):
    p = r.randint(1, 20 * teams) if i % 2 else r.randint(1, n)                     # half in teams, half anyone
    lo = p0 + (p - 1) * 50; tq = q0 + ((p - 1) // 20) * 500
    sample = [fid(lo + k) for k in range(0, 50, 5)] + [fid(tq + r.randrange(500 * teams) % (500 * teams)) for _ in range(20)] + [fid(q0 + ((p - 1) // 20 % teams) * 500 + k) for k in range(10)] \
           + [fid(p0 + r.randrange(50 * n)) for _ in range(140)] + r.sample(VP, 5) + [PUB, T, V, fid(1 + p), fid(n + 1 + r.randint(1, teams))]
    want = {x[0] for x in su.execute(TRUTH, dict(p=fid(1 + p), s=sample)).fetchall()}; seen_total += len(want)
    mism["node"] += {x[0] for x in w.run(fid(1 + p), "SELECT id::text FROM node WHERE id = ANY(%s::uuid[])", (sample,))} != want
    mism["may_see"] += {x[0] for x in w.run(fid(1 + p), "SELECT x::text FROM unnest(%s::uuid[]) x WHERE core_may_see(x)", (sample,))} != want
    # the batch check, given the sample twice over with NULLs, answers exactly the visible ids (core/sql/reading/changes.sql)
    mism["may_see_any"] += {x[0] for x in w.run(fid(1 + p), "SELECT x::text FROM unnest(core_may_see_any(%s::uuid[] || %s::uuid[] || ARRAY[NULL::uuid])) x", (sample, sample))} != want
    CF = " AND source <> 'core' AND left(source, 5) <> 'core:' AND source <> 'consent' AND source <> 'confirm' AND source NOT IN (SELECT source FROM core_reserved_source)"   # content facts
    havef = {x[0] for x in su.execute("SELECT DISTINCT node::text FROM fact WHERE node = ANY(%s::uuid[])" + CF, (sample,)).fetchall()}
    mism["fact"] += {x[0] for x in w.run(fid(1 + p), "SELECT DISTINCT node::text FROM fact WHERE node = ANY(%s::uuid[])" + CF, (sample,))} != want & havef
C.add("20 callers x about 190 nodes each: naive reads of node and fact, core_may_see and core_may_see_any, equal an independent walk over the links", sum(mism.values()) == 0 and seen_total > 200,
      "mismatches %s; %d (caller, node) pairs visible in the samples" % (mism, seen_total))

# ---------- core_may_see_any gives nothing away: no caller, no rights, only ids it was given
FN = one("SELECT array_to_string(proacl, ',') FROM pg_proc WHERE proname = 'core_may_see_any'")
C.add("core_may_see_any: PUBLIC may not run it; core_app may (as core_may_see)", "core_app=X" in FN and not any(e.startswith("=") for e in FN.split(",")), FN)
C.add("core_may_see_any with no caller set answers no ids, whatever it is given", w.run(None, "SELECT cardinality(core_may_see_any(%s::uuid[]))", ([PUB, T, V],))[0][0] == 0)
C.add("core_may_see_any(NULL) answers no ids", w.run(V, "SELECT cardinality(core_may_see_any(NULL))")[0][0] == 0)
ANY_ = "SELECT x::text FROM unnest(core_may_see_any(%s::uuid[])) x"
got_o, got_v = {x[0] for x in w.run(O, ANY_, (VP + [PUB],))}, {x[0] for x in w.run(V, ANY_, (VP + [PUB],))}
C.add("core_may_see_any: the outsider given the victim's private nodes and a public page gets the public page only; the victim gets all",
      got_o == {PUB} and got_v == set(VP) | {PUB}, (len(got_o), len(got_v), len(VP)))
C.add("core_may_see_any returns only ids it was given (never a node it was not asked about)", {x[0] for x in w.run(V, ANY_, ([X],))} == {X})

# ---------- landed setups behind the walls (core/sql/packages/kinds.sql): the three ways a landing could reach too far
import uuid as _u
def J(d): return json.dumps(d)
LA, LX, LG, LW, LS, LK, LGX, LSX, LKX = (str(_u.uuid4()) for _ in range(9))
for p_ in (LA, LX): w.mk(p_, "INSERT INTO node (id, body) VALUES (%s, %s)", (p_, J({"kind": "Person", "name": "b2"})))
w.mk(LA, "INSERT INTO node (id, body) VALUES (%s, %s)", (LG, J({"kind": "Group", "name": "private"}))); w.link(LA, LG, LG, 2)
w.mk(LA, "INSERT INTO node (id, body) VALUES (%s, %s)", (LW, J({"kind": "Collection", "name": "shared work"}))); w.link(LA, LW, LG, 5)
for (who, s_, k_) in ((LA, LS, LK), (LX, LSX, LKX)):
    w.mk(who, "INSERT INTO node (id, body) VALUES (%s, %s)", (s_, J({"kind": "Setup", "name": "crm", "version": 1, "shape": "Setup/1"})))
    w.mk(who, "INSERT INTO node (id, body) VALUES (%s, %s)", (k_, J({"kind": "Kind", "name": "Card", "fields": ["title"], "shape": "Kind/1"})))
    w.link(who, k_, s_, 5)
w.link(LA, LG, LS, 110)                                                   # admin lands on the private group
w.mk(LX, "INSERT INTO node (id, body) VALUES (%s, %s)", (LGX, J({"kind": "Group", "name": "mine"}))); w.link(LX, LGX, LGX, 2); w.link(LX, LGX, LSX, 110)
w.link(LA, LX, LW, 3)                                                     # the stranger may write in the shared collection only
C.add("landed: the stranger cannot see the private group", w.run(LX, "SELECT core_may_see(%s)", (LG,))[0][0] is False)
rows_ = w.run(LX, "SELECT scope::text, by::text FROM landed")
C.add("landed: a stranger listing landed sees only \"all\" and own scopes, no `by` of a hidden scope", all(r[0] in (ALL, LGX) for r in rows_) and (LGX, LX) in rows_ and LA not in [r[1] for r in rows_], rows_)
C.add("landed_kind: the stranger sees no kind of the hidden scope", w.run(LX, "SELECT count(*) FROM landed_kind WHERE scope = %s", (LG,))[0][0] == 0 and w.run(LX, "SELECT count(*) FROM landed_kind WHERE scope = %s", (LGX,))[0][0] == 1)
C.add("landed: the owner of the private group sees its landing", w.run(LA, "SELECT count(*) FROM landed WHERE scope = %s", (LG,))[0][0] == 1)
for fn in ("b2_check(%s::uuid, '{}'::jsonb, '{}'::uuid[])", "b2_json('{}')", "b2_shape_known('Kind/1')"):
    r_ = w.act(LX, "SELECT " + fn.replace("%s", "'" + LX + "'"))
    C.add("core_app calling %s directly is refused" % fn.split("(")[0], r_.startswith("refused") and "permission denied" in r_, r_)
LC = str(_u.uuid4())
w.mk(LX, "INSERT INTO node (id, body) VALUES (%s, %s)", (LC, J({"kind": "Card", "title": "t", "secret_field": 1})))
r_ = w.act(LX, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (LC, LW))
C.add("a stranger's undeclared field entering a hidden scope is refused, and the text names no hidden id", r_.startswith("refused") and "secret_field" in r_ and LG not in r_ and LS not in r_ and LA not in r_, r_)
C.add("the triggers read every landing: core_owner (their definer) has BYPASSRLS (core/sql/logins.sql), so FORCE filters callers only",
      one("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'core_owner'") is True)
LS2, LC2 = str(_u.uuid4()), str(_u.uuid4())                               # v2 drops Card: Card is frozen on the hidden group
w.mk(LA, "INSERT INTO node (id, body) VALUES (%s, %s)", (LS2, J({"kind": "Setup", "name": "crm", "version": 2, "shape": "Setup/1"})))
w.link(LA, LG, LS2, 110)
w.mk(LX, "INSERT INTO node (id, body) VALUES (%s, %s)", (LC2, J({"kind": "Card", "title": "t"})))
r_ = w.act(LX, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (LC2, LW))
C.add("a stranger's frozen-kind node entering a collection inside a group it cannot see is refused, text names no hidden id", r_.startswith("refused") and "frozen" in r_ and LG not in r_ and LS2 not in r_, r_)
r_ = w.act(LA, "UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = 110", (LG, LS))
C.add("ending a landing by UPDATE of until, as core_app: no row (wall link_upd admits only see/change)", r_ == "no row", r_)
try:
    with su.transaction():                                                # the admin as caller, past the walls (superuser): only rules_land is left
        su.execute("SELECT set_config('core.caller', %s, true)", (LA,))
        su.execute("UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = 110", (LG, LS)); r_ = "done"
except psycopg.Error as e: r_ = "refused: " + str(e).split("\n")[0]
C.add("ending a landing by UPDATE of until, past the walls (owner role): refused by rules_land", r_.startswith("refused") and "never taken back" in r_, r_)
C.add("the landing is still live", one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 110 AND until IS NULL", (LG, LS)) == 1)

# ---------- only you can create your own id, all as core_app directly ----------
DEE, EVE = str(_u.uuid4()), str(_u.uuid4())
w.run(DEE, "SELECT core_node_self(%s)", (J({"kind": "Person", "name": "Dee"}),))
def own(caller, sql, p=None):
    try: w.run(caller, sql, p); return "done"
    except psycopg.Error as e: return "refused: " + str(e).split("\n")[0]
cols = sorted(r[0] for r in su.execute("SELECT column_name FROM information_schema.column_privileges WHERE table_schema = 'public' "
                                         "AND table_name = 'node' AND grantee = 'core_app' AND privilege_type = 'INSERT'").fetchall())
C.add("core_app's INSERT on node is the body column only (it names no id)", cols == ["body"], cols)
r_free = own(DEE, "INSERT INTO node (id, body) VALUES (%s, 'squat')", (EVE,))
C.add("squat before the victim's first write: core_app cannot create a node at another person's (future) id", r_free.startswith("refused") and "permission denied" in r_free, r_free)
r_hid = own(DEE, "INSERT INTO node (id, body) VALUES (%s, 'squat')", (LG,))
C.add("an existing hidden group's id is refused the SAME way as a free id (no oracle)", r_hid == r_free.replace(EVE, LG) or (r_hid.startswith("refused") and "permission denied" in r_hid), (r_hid, r_free))
r_col = own(DEE, "INSERT INTO node (id, body) VALUES (%s, 'squat')", (LW,))
C.add("an existing collection's id: the same refusal", r_col.startswith("refused") and "permission denied" in r_col, r_col)
r_self = own(DEE, "SELECT core_node_self('again')")
C.add("core_node_self only ever creates the caller's own id (a second time: already exists, never another id)", r_self.startswith("refused") and "duplicate" in r_self, r_self)
C.add("no node was made at the victim's id", one("SELECT count(*) FROM node WHERE id = %s", (EVE,)) == 0)
r_mem = own(DEE, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (DEE, EVE))
C.add("squat then member: with no node at the victim's id there is nothing to join", r_mem.startswith("refused"), r_mem)
w.run(EVE, "SELECT core_node_self(%s)", (J({"kind": "Person", "name": "Eve"}),))
C.add("the victim arriving later creates their own person node and holds its change link",
      one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3 AND until IS NULL", (EVE, EVE)) == 1)
k1 = w.run(DEE, "SELECT id::text, created FROM core_node_key('memo-1', 'a')")[0]; k2 = w.run(EVE, "SELECT id::text, created FROM core_node_key('memo-1', 'b')")[0]
C.add("two callers with the same key get different nodes, both created", k1[0] != k2[0] and k1[1] and k2[1], (k1, k2))
k1b = w.run(DEE, "SELECT id::text, created FROM core_node_key('memo-1', 'changed')")[0]
C.add("a repeat with the same key writes nothing twice and answers the existing id", k1b == (k1[0], False) and one("SELECT body FROM node WHERE id = %s", (k1[0],)) == "a", k1b)
C.add("the derivation is the core's, from the caller it set: Dee's key never lands on Eve's derived id or on any person's id",
      w.run(DEE, "SELECT core_key_id('memo-1')::text")[0][0] == k1[0] and k1[0] not in (DEE, EVE))
r_set = own(DEE, "INSERT INTO node (id, body) VALUES (%s, 'craft')", (k2[0],))
C.add("Dee cannot insert at Eve's derived id directly either", r_set.startswith("refused") and "permission denied" in r_set, r_set)
# ---------- joining gives members and the admin no rights over the person ----------
ADM, PAL, PIP, ODD = (str(_u.uuid4()) for _ in range(4))
for x, nm in ((ADM, "Adm"), (PAL, "Pal"), (PIP, "Pip"), (ODD, "Odd")): w.run(x, "SELECT core_node_self(%s)", (J({"kind": "Person", "name": nm}),))
GJ = w.run(ADM, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "join"}),))[0][0]
GK = w.run(ADM, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "other"}),))[0][0]
def consent(who, grp, secs=600, src="consent", kind="member"):
    return own(who, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent', %s::text, 'group', %s::text, 'until', (now() + make_interval(secs => %s))::text), %s)", (who, kind, grp, secs, src))
def join(by, person, grp): return own(by, "SELECT core_member_add(%s, %s)", (person, grp))
C.add("no consent: the admin cannot add the person to its group", join(ADM, PIP, GJ).startswith("refused"))
consent(PAL, GJ); C.add("Pal consents, the admin adds Pal (co-member for the acts below)", join(ADM, PAL, GJ) == "done")
C.add("a consent written by someone else on the person's node is refused at the write (no change on it)", consent_other := own(ADM, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (PIP, J({"consent": "member", "group": GJ, "until": "2999-01-01T00:00:00Z"}))).startswith("refused"))
consent(PIP, GK); C.add("a consent for another group does not admit to this one", join(ADM, PIP, GJ).startswith("refused"))
join(ADM, PIP, GK); own(PIP, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (PIP, GK))   # use that consent up, Pip leaves
consent(PIP, GJ, secs=-5); C.add("an expired consent does not admit", join(ADM, PIP, GJ).startswith("refused"))
consent(PIP, GJ, secs=8 * 86400); C.add("a consent longer than 7 days does not admit", join(ADM, PIP, GJ).startswith("refused"))
NOTE = w.run(PIP, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]
own(PIP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (NOTE, J({"consent": "member", "group": GJ, "until": "2999-01-01T00:00:00Z"})))
C.add("a consent written on a node that is not the writer's own identity node admits nothing", join(ADM, NOTE, GJ).startswith("refused"))
consent(PIP, GJ, src="note"); C.add("a fact with another source is not a consent", join(ADM, PIP, GJ).startswith("refused"))
own(PIP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (PIP, J({"consent": "member", "group": GJ, "until": "not a time"})))
C.add("a consent with a bad 'until' is skipped, not an error that blocks joins", join(ADM, PIP, GJ).startswith("refused") and "may not add" in join(ADM, PIP, GJ))
consent(PIP, GJ)
C.add("a plain INSERT still meets the wall (change on both ends): the consent join goes only through core_member_add", own(ADM, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (PIP, GJ)).startswith("refused"))
C.add("Pip consents: the admin adds Pip once", join(ADM, PIP, GJ) == "done")
C.add("joins without consent leave nothing; the used consents count 2 (GK, GJ)", one("SELECT count(*) FROM fact WHERE node = %s AND source IN ('consent', 'consent-used') AND body ? 'consent_used'", (PIP,)) == 2)
C.add("no grant on Pip was made by joining (only Pip's own change link)", one("SELECT count(*) FROM link WHERE dst = %s AND kind IN (2, 3) AND until IS NULL", (PIP,)) == 1)
own(PIP, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (PIP, GJ))
C.add("used consent: after Pip leaves, the admin cannot re-add Pip", join(ADM, PIP, GJ).startswith("refused"))
consent(PIP, GJ); join(ADM, PIP, GJ)
ACTS = [("edit Pip's node", "UPDATE node SET body = 'pwned', rev = rev + 1 WHERE id = %s", (PIP,)),
        ("add a fact on Pip", "INSERT INTO fact (node, body, source) VALUES (%s, '{\"x\":1}', 'x')", (PIP,)),
        ("grant itself see on Pip", "INSERT INTO link (src, dst, kind) VALUES (%(me)s, %s, 2)", (PIP,)),
        ("grant itself change on Pip", "INSERT INTO link (src, dst, kind) VALUES (%(me)s, %s, 3)", (PIP,)),
        ("end Pip's own change link", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (PIP, PIP)),
        ("put Pip into another group it holds", "INSERT INTO link (src, dst, kind) VALUES (%s, %(g)s, 1)", (PIP,)),
        ("write a consent in Pip's name", "INSERT INTO fact (node, body, source) VALUES (%s, '{\"consent\":\"member\"}', 'consent')", (PIP,)),
        ("make Pip public (a see grant from \"all\")", "INSERT INTO link (src, dst, kind) VALUES ('%s'::uuid, %%s, 2)" % ALL, (PIP,)),
        ("erase Pip's node", "DELETE FROM node WHERE id = %s", (PIP,))]
for who, nm in ((PAL, "a co-member"), (ADM, "the admin")):
    for title, sql, prm in ACTS:
        q = sql.replace("%(me)s", "'" + who + "'").replace("%(g)s", "'" + GK + "'")
        r_ = own(who, q, prm)
        C.add("%s cannot %s" % (nm, title), r_ != "done" or "UPDATE" in q or "DELETE" in q, r_)
C.add("Pip's node unchanged by any of it: body not 'pwned', one change link, Pip in no other group",
      one("SELECT count(*) FROM node WHERE id = %s", (PIP,)) == 1 and one("SELECT body FROM node WHERE id = %s", (PIP,)) != "pwned" and one("SELECT count(*) FROM link WHERE dst = %s AND kind = 3", (PIP,)) == 1
      and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (PIP, GK)) == 0)
# ---------- reserved facts, owners, containers, the search_idx per-pair lock ----------
import threading as _th, time as _tm
OWN, WRK, OTH, PER, BYS = (str(_u.uuid4()) for _ in range(5))
for x in (OWN, WRK, OTH, PER, BYS): w.run(x, "SELECT core_node_self(%s)", (J({"kind": "Person"}),))
QQ = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Queue"}),))[0][0]
IT = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Work"}),))[0][0]
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (IT, QQ))
for x in (WRK, OTH):
    w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (x, QQ)); w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (x, IT))
lease = w.run(WRK, "SELECT lease::text FROM core_claim(%s, 60)", (QQ,))[0][0]
def fact_as(who, node, body, src): return own(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, J(body), src))
C.add("a change holder cannot forge a lease fact to steal a live lease", fact_as(OTH, IT, {"op": "lease", "lease": str(_u.uuid4()), "until": "2999-01-01T00:00:00Z"}, "queue").startswith("refused"))
C.add("a change holder cannot forge a done fact (finish with an invented lease)", fact_as(OTH, IT, {"op": "done", "lease": str(_u.uuid4())}, "queue").startswith("refused"))
C.add("a change holder cannot block the holder with a forged done", fact_as(WRK, IT, {"op": "done"}, "queue").startswith("refused")
      and own(WRK, "SELECT core_done(%s, %s, '{}'::jsonb)", (IT, lease)) == "done")
for src, body in (("erase", {"op": "erase"}), ("sign", {"op": "signed-act", "hash": "x"}), ("worker", {"op": "run"}),
                  ("consent-used", {"consent_used": "1"}), ("brain-api:loop-cap", {"x": 1})):
    C.add("a caller cannot write source '%s' on a node it changes" % src, fact_as(PER, PER, body, src).startswith("refused"))
C.add("a non-operator cannot write a meter limit", fact_as(PER, PER, {"meter": "m", "limit": 10}, "self").startswith("refused"))
C.add("a non-operator cannot write a negative use (release)", fact_as(PER, PER, {"meter": "m", "use": -1}, "self").startswith("refused"))
C.add("a non-operator cannot write a loop cap", fact_as(PER, PER, {"kind": "loop-cap", "limit": 10**6}, "x").startswith("refused"))
C.add("core_sign_record writes only on the caller's own node", own(PER, "SELECT core_sign_record('h', 'batch', 1, %s)", (PER,)) == "done"
      and one("SELECT count(*) FROM fact WHERE node = %s AND source = 'sign'", (PER,)) == 1)
C.add("core_worker_record is refused to everyone but the worker", own(PER, "SELECT core_worker_record(%s, '{}')", (PER,)).startswith("refused"))
OPR0 = one("SELECT core_operator()::text"); WK = w.run(OPR0, "SELECT core_key_id('core:worker')::text")[0][0]   # the worker's identity at the operator's seed key
if not w.run(OPR0, "SELECT core_worker()")[0][0]:                                # a stand without worker.sql: made here, as lc.world() does
    w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(OPR0, "SELECT core_worker_repair()")
C.add("...the operator too (worker records are the worker's alone)", own(OPR0, "SELECT core_worker_record(%s, '{}')", (PER,)).startswith("refused"))
# owners
w.run(PER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (BYS, PER))      # Per grants Bys change on Per's own node
C.add("a change holder cannot end the person's own change on their identity node", own(BYS, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (PER, PER)) != "done"
      and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (PER, PER)) == 1)
GB = w.run(BYS, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]
C.add("a change holder cannot join the person into its group (member out of an identity)", own(BYS, "SELECT core_member_add(%s, %s)", (PER, GB)).startswith("refused"))
C.add("a change holder cannot use the person as a group (member into an identity)", own(BYS, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (BYS, PER)).startswith("refused"))
C.add("the person still joins a group they hold change on themselves", own(PER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (PER, w.run(PER, "SELECT core_node_new('{\"kind\":\"Group\"}')::text")[0][0])) == "done")
NN = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (OTH, NN))
C.add("another editor cannot end the creator's change", own(OTH, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OWN, NN)) != "done"
      and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (OWN, NN)) == 1)
C.add("the creator still ends another editor's change", own(OWN, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OTH, NN)) == "done")
C.add("N -change-> N on a non-identity node is refused (a holder nobody can act as)", own(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (NN, NN)).startswith("refused"))
# containers
CL = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Collection"}),))[0][0]
C.add("a person's identity node cannot be filed in a collection", own(PER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (PER, w.run(PER, "SELECT core_node_new('{\"kind\":\"Collection\"}')::text")[0][0])).startswith("refused"))
GM = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]; w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OWN, GM))
C.add("a group (it has a member) cannot be filed in a collection", own(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (GM, CL)).startswith("refused"))
C.add("a group with no member cannot be filed in a collection either", own(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0], CL)).startswith("refused"))
GC = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Team"}),))[0][0]; w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (GC, CL))
C.add("a node filed in a collection cannot become a group (member into it)", own(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OWN, GC)).startswith("refused"))
C.add("core_containment_check is 0", one("SELECT core_containment_check()") == 0)
# search_idx: a grant ended while the other grant kind is added on the same pair (the reading/indexes shortfall), forced order
SN = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "t": "zebraword"}),))[0][0]
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (PER, SN))
c2 = app_conn(DB); c1 = app_conn(DB)
t2 = c2.transaction(); t2.__enter__(); c2.execute("SELECT set_config('core.caller', %s, true)", (OWN,))
c2.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (PER, SN))           # T2 adds change, not committed
res = {}
def t1():
    try:
        with As(c1, OWN) as x: x.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (PER, SN)); res["ok"] = True
    except Exception as e: res["err"] = str(e)
th = _th.Thread(target=t1); th.start(); _tm.sleep(1.0); t2.__exit__(None, None, None); th.join(10)
C.add("search_idx: ending 'see' while 'change' is added on the same pair keeps the rows (per-pair lock)", res.get("ok") and
      one("SELECT count(*) FROM search_idx WHERE key = %s AND node = %s", (PER, SN)) > 0 and one("SELECT core_search_check()") == 0, res)
c1.close(); c2.close()
# ---------- vouch, order, the past, landing ----------
OPR = one("SELECT core_operator()::text")
C.add("the operator is defined (the install id, or else the first holder of change on \"all\")", OPR is not None, OPR)
VN = w.run(PER, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "v": 1}),))[0][0]
C.add("a non-operator cannot vouch", own(PER, "SELECT core_vouch(%s, 1)", (VN,)).startswith("refused"))
ON = w.run(OPR, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "v": 1}),))[0][0]
C.add("the operator vouches its own node: marked at that revision", own(OPR, "SELECT core_vouch(%s, 1)", (ON,)) == "done" and one("SELECT core_vouched_now(%s)", (ON,)) is True)
w.run(OPR, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (PER, ON))
w.run(PER, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "v": 2}), ON))
C.add("any later save clears the mark (here another editor's)", one("SELECT core_vouched_now(%s)", (ON,)) is False)
A1n = w.run(PER, "SELECT core_node_new('{\"kind\":\"Note\"}')::text")[0][0]; A2n = w.run(PER, "SELECT id::text FROM core_node_key('zz-low-id', '{\"kind\":\"Note\"}')")[0][0]
C.add("seq follows insert order, whatever the ids", one("SELECT (SELECT seq FROM node WHERE id = %s) < (SELECT seq FROM node WHERE id = %s)", (A1n, A2n)) is True)
SV = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "secret": "draft"}),))[0][0]
w.run(OWN, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note"}), SV))
w.run(OWN, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (SV, J({"said": "hi"})))
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (OTH, SV))
seen_src = sorted({r[0] for r in w.run(OTH, "SELECT source FROM fact WHERE node = %s", (SV,))})
C.add("a see holder reads content facts but not the change record (earlier bodies)", seen_src == ["note"], seen_src)
C.add("a change holder reads the change record", "core" in {r[0] for r in w.run(OWN, "SELECT source FROM fact WHERE node = %s", (SV,))})
SC = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Collection"}),))[0][0]
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (OTH, SC))
STP = w.run(OTH, "SELECT core_node_new(%s)::text", (J({"kind": "Setup", "name": "x16", "version": 2}),))[0][0]
w.run(OTH, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (OWN, STP))
C.add("an editor who is not the scope's creator cannot land a setup on it", own(OTH, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (SC, STP)).startswith("refused"))
BIG = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Setup", "name": "x16b", "version": 2147483647}),))[0][0]
C.add("a setup version beyond 1,000,000 cannot be landed", own(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (SC, BIG)).startswith("refused"))
# ---------- creators, rules, versions and reads at their edges ----------
B1N = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]; w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (OTH, B1N))
C.add("the creator is the one the create record names (not link order)", one("SELECT holder::text FROM core_creator WHERE node = %s", (B1N,)) == OWN
      and one("SELECT by::text FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.create'", (B1N,)) == OWN)
C.add("core_creator agrees with the create record of every node that has one",
      one("SELECT count(*) FROM core_creator k JOIN LATERAL (SELECT f.by FROM fact f WHERE f.node = k.node AND f.source = 'core' AND f.body->>'op' = 'node.create' ORDER BY f.id LIMIT 1) r ON true WHERE r.by <> k.holder") == 0)
ROSTER = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Collection", "name": "People"}),))[0][0]
WSG = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]; w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OWN, WSG))
with su.transaction():                       # old data, written past the wall: a person in a roster, a group in a workspace
    su.execute("ALTER TABLE link DISABLE TRIGGER link_rights")
    su.execute("SELECT set_config('core.caller', %s, true)", (OWN,))
    su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5), (%s, %s, 5)", (PER, ROSTER, WSG, ROSTER))
    su.execute("ALTER TABLE link ENABLE TRIGGER link_rights")
C.add("setup: the old shapes are there, and the check counts them", one("SELECT core_containment_check()") >= 2)
C.add("core_containment_repair ends exactly those links", one("SELECT core_containment_repair()") >= 2 and one("SELECT core_containment_check()") == 0
      and one("SELECT count(*) FROM link WHERE dst = %s AND kind = 5", (ROSTER,)) == 0)
r_su = own(OWN, "SELECT 1") and None
try:
    with su.transaction():
        su.execute("SELECT set_config('core.caller', %s, true)", (OWN,)); su.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"op\":\"done\"}', 'queue')", (IT,))
    r_su = "done"
except psycopg.Error as e: r_su = "refused: " + str(e).split("\n")[0]
C.add("the reserved-source guard fails closed: even the superuser (not core_owner or core_rec) is refused", r_su.startswith("refused"), r_su)
S6N = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (OTH, S6N)); w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (WRK, S6N))
C.add("a non-creator editor may grant see onward", own(OTH, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (BYS, S6N)) == "done")
C.add("...and change (any holder of change grants)", own(OTH, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (BYS, S6N)) == "done")
KG = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "operator-like"}),))[0][0]; w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OWN, KG))
w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (KG, S6N))
C.add("the creator's grant to a group (such as the operator group's on a shared node) cannot be ended by another holder",
      own(OTH, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (KG, S6N)) != "done" and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (KG, S6N)) == 1)
C.add("a grant a non-creator wrote (OTH gave BYS change) is ended by the creator or any holder: here OWN", own(OWN, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (BYS, S6N)) == "done")
C.add("...and may not end someone else's grant", own(OTH, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (WRK, S6N)) != "done"
      and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (WRK, S6N)) == 1)
C.add("...but ends its own", own(OTH, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OTH, S6N)) == "done")
C.add("the creator ends anyone's grant", own(OWN, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (WRK, S6N)) == "done")
S7G = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]
cid = w.run(PER, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent','member','group',%s::text,'until',(now()+interval '1 hour')::text), 'consent') RETURNING id", (PER, S7G))[0][0]
w.run(PER, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent_used', %s::text), 'consent')", (PER, cid))
C.add("a consent_used body under the person's own source does not burn the consent", own(OWN, "SELECT core_member_add(%s, %s)", (PER, S7G)) == "done")
QS = w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Queue"}),))[0][0]
early = w.run(OWN, "SELECT id::text FROM core_node_key('zzzz-late-key', '{\"kind\":\"Work\"}')")[0][0]
late = w.run(OWN, "SELECT core_node_new('{\"kind\":\"Work\"}')::text")[0][0]
for x in (early, late): w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, QS))
C.add("claim takes the item created first (seq), whatever the ids", w.run(OWN, "SELECT item::text FROM core_claim(%s, 60)", (QS,))[0][0] == early)
ACC = w.run(OPR, "SELECT core_node_new(%s)::text", (J({"kind": "Account"}),))[0][0]; w.run(OPR, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (PER, ACC))
GS = w.run(PER, "SELECT core_node_new(%s)::text", (J({"kind": "Setup", "name": "g16", "version": 1}),))[0][0]
w.run(PER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (w.run(PER, "SELECT core_node_new(%s)::text", (J({"kind": "Gate", "meter": "payg", "limit": 10**9}),))[0][0], GS))
C.add("a Gate cannot reach an account the lander did not create (landing needs the scope's creator)", own(PER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ACC, GS)).startswith("refused")
      and one("SELECT count(*) FROM meter WHERE node = %s", (ACC,)) == 0)
# ---------- a right to change that ends lets nobody join or file: refused at the write, nothing left behind ----------
ENDS = "a right to change that ends gives no more time than it has"
JA, JB = (str(_u.uuid4()) for _ in range(2))
for x in (JA, JB): w.run(x, "SELECT core_node_self(%s)", (J({"kind": "Person"}),))
JG = w.run(JA, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "lent for an hour"}),))[0][0]
JN = w.run(JA, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "lent": "for an hour"}),))[0][0]
JC = w.run(JB, "SELECT core_node_new(%s)::text", (J({"kind": "Collection"}),))[0][0]
for d_ in (JG, JN): w.run(JA, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')", (JB, d_))
fb0 = one("SELECT core_filing_check()")
r_ = own(JB, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (JB, JG))
C.add("joining a group by a right to change of one hour is refused, and leaves nothing behind (no member link, no closure row)",
      r_.startswith("refused") and ENDS in r_ and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (JB, JG)) == 0
      and one("SELECT count(*) FROM closure WHERE node = %s AND anc = %s", (JB, JG)) == 0, r_)
r_ = own(JB, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (JN, JC))
C.add("filing a record by a right to change that ends is refused, and leaves nothing behind (no filing, no closure row, the filing check unchanged)",
      r_.startswith("refused") and ENDS in r_ and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (JN, JC)) == 0
      and one("SELECT count(*) FROM closure WHERE node = %s AND anc = %s", (JN, JC)) == 0 and one("SELECT core_filing_check()") == fb0, r_)
# ---------- filing: what the sweep cannot decide at the write is counted by the check and ended by the repair ----------
import time as _t17
FA, FB = (str(_u.uuid4()) for _ in range(2))
for x in (FA, FB): w.run(x, "SELECT core_node_self(%s)", (J({"kind": "Person"}),))
FBC = w.run(FB, "SELECT core_node_new(%s)::text", (J({"kind": "Collection"}),))[0][0]
base = one("SELECT core_filing_check()")
NA = w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "case": "a"}),))[0][0]
w.run(FA, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '2 seconds')", (FB, NA))
# FB filing NA under that 2-second right was rightful; it is refused now, by decision: a right to change that ends lets nobody file.
# Such a filing can only be left over from before, so it is laid by the owner, past the wall, as an older brain holds it:
with su.transaction():
    su.execute("ALTER TABLE link DISABLE TRIGGER link_rights"); su.execute("SELECT set_config('core.caller', %s, true)", (FB,))
    su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (NA, FBC))
    su.execute("ALTER TABLE link ENABLE TRIGGER link_rights")
_t17.sleep(3)
C.add("filing (a) a grant that expires by the clock (the filing laid as an older brain holds it): the check counts the filing left behind", one("SELECT core_filing_check()") >= base + 1)
AC17 = w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Collection"}),))[0][0]; w.run(FA, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (FB, AC17))
NB = w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "case": "b"}),))[0][0]; w.run(FA, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (NB, AC17))
w.run(FB, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (NB, FBC))
w.run(FA, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5", (NB, AC17))
C.add("filing (b) a node taken out of the shared container: the check counts the filing left behind", one("SELECT core_filing_check()") >= base + 2)
rep = one("SELECT core_filing_repair()")
C.add("filing: the repair ends both, and the check is back where it was", rep >= 2 and one("SELECT core_filing_check()") == base
      and one("SELECT count(*) FROM link WHERE dst = %s AND kind = 5 AND src IN (%s, %s)", (FBC, NA, NB)) == 0, (rep, base))
G1, G2, G3 = (w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0] for _ in range(3))
NC = w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "case": "c"}),))[0][0]
for s_, d_ in ((G1, G2), (G2, G3)): w.run(FA, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (s_, d_))
w.run(FB, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent','member','group',%s::text,'until',(now()+interval '1 hour')::text), 'consent')", (FB, G1))
w.run(FA, "SELECT core_member_add(%s, %s)", (FB, G1)); w.run(FA, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (G3, NC))
w.run(FB, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (NC, FBC))
w.run(FA, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (G2, G3))
# old data: a Group with no member filed in a collection (written with the wall off):
# core_filing_check counts it and core_filing_repair ends it
OG = w.run(FA, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]
w.run(FA, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (FB, OG))   # the creator grants change, as anyone may
with su.transaction():
    su.execute("ALTER TABLE link DISABLE TRIGGER link_rights"); su.execute("SELECT set_config('core.caller', %s, true)", (FB,))
    su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (OG, FBC))
    su.execute("ALTER TABLE link ENABLE TRIGGER link_rights")
b17 = one("SELECT core_filing_check()")
C.add("old data: a Group filed in a collection is counted by core_filing_check", b17 >= 1, b17)
C.add("old data: core_filing_repair ends it, and the check is back to 0 for it",
      one("SELECT core_filing_repair()") >= 1 and one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (OG, FBC)) == 0
      and one("SELECT core_filing_check()") == b17 - 1)
C.add("filing (c) a chain broken two groups up is swept at the write (closure is transitive): the filing is gone, nothing for the check",
      one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (NC, FBC)) == 0 and one("SELECT core_filing_check()") == base)
# ---------- the verify login reads no table, calls nothing but its report, connects once ----------
def as_verify(sql):
    try:
        with su.transaction():
            su.execute("SET LOCAL ROLE core_verify"); r = su.execute(sql).fetchall(); return ("rows", r)
    except psycopg.Error as e: return ("refused", str(e).split("\n")[0])
r_tab = as_verify("SELECT count(*) FROM node")
C.add("core_verify cannot read a table (node)", r_tab[0] == "refused", r_tab)
r_fn = as_verify("SELECT public.core_may_see('%s')" % OWN)
C.add("core_verify cannot call any other function (core_may_see)", r_fn[0] == "refused", r_fn)
r_chk = as_verify("SELECT public.core_closure_check()")
C.add("core_verify cannot call a check function directly", r_chk[0] == "refused", r_chk)
r_rep = as_verify("SELECT name, faults FROM core_report.verify_report()")
C.add("core_verify runs its one report: every check named, synchronous_commit included", r_rep[0] == "rows" and any(n == "core_closure_check" for n, f in r_rep[1])
      and any(n == "synchronous_commit" for n, f in r_rep[1]), r_rep)
C.add("core_verify connects at most once (CONNECTION LIMIT 1) and holds no other role", one("SELECT rolconnlimit FROM pg_roles WHERE rolname = 'core_verify'") == 1
      and one("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = 'core_verify'") == 0)
# ---------- (core/sql/access/walls.sql) an automation's run record is read by
# whoever may see the automation; nothing else the worker or the core writes is. The record is kept in run_kept (core/sql/work/runs.sql)
# and is no fact: a page reads it with the record's facts (core_node_page), and the stream of changes does not tell of it. Three cases:
#  (a) a see-only holder of an Automation reads its run record on the page;
#  (b) the same holder does not read the item's run-detail, nor any other worker or reserved fact (nor the change record);
#  (c) a run record on a node the caller cannot see stays hidden: on the page, in the table of facts and through core_stream.
# The facts are written the way core/api/worker.py writes them: core_worker_record as the worker's identity (last_run, record).
SEER, NOB = str(_u.uuid4()), str(_u.uuid4())
for x in (SEER, NOB): w.run(x, "SELECT core_node_self(%s)", (J({"kind": "Person"}),))
h0, t0 = w.run(OPR, "SELECT h, t FROM core_stream_mark()")[0]
AU = w.run(OPR, "SELECT core_node_new(%s)::text", (J({"kind": "Automation", "name": "r21"}),))[0][0]
AIT = w.run(OPR, "SELECT core_node_new(%s)::text", (J({"kind": "Work"}),))[0][0]           # the run's item
AU2 = w.run(OPR, "SELECT core_node_new(%s)::text", (J({"kind": "Automation", "name": "r21 hidden"}),))[0][0]
for n in (AU, AIT): w.run(OPR, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (SEER, n))   # see only, on the automation and its item
for n in (AU, AIT, AU2): w.run(OPR, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (WK, n))   # the worker changes them (through its collections on a stand)
wrec = lambda n, b: w.run(WK, "SELECT core_worker_record(%s, %s::jsonb)", (n, J(b)))[0][0]
RUN = wrec(AU, {"kind": "run", "state": "failed", "at": "2026-11-24T00:00:00Z", "item": AIT, "rev": 1, "reason": "refused"})
DETAIL = wrec(AIT, {"op": "run-detail", "state": "failed", "reason": "run_as may not see the trigger node"})
REFUSED = wrec(AIT, {"op": "refused", "why": "run_as may not see the trigger node"})
WOTHER = wrec(AU, {"op": "refused", "why": "a worker fact on the automation that is not its run record"})
NOKIND = wrec(AU, {"state": "done", "run": "kind"})                                      # "run" as a key or value, not as body.kind
RES = {src: w.run_owner(OPR, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (AU, J({"kind": "run", "op": "x"}), src))[0][0]
       for src in ("queue", "sign", "erase", "consent-used", "brain-api:loop-cap")}       # SETUP: reserved sources with a run-shaped body
RUN2 = wrec(AU2, {"kind": "run", "state": "done", "at": "2026-11-24T00:00:00Z", "item": AIT, "rev": 1})
NOTE_AU = w.run(OPR, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note') RETURNING id", (AU, J({"said": "content"})))[0][0]
NOTE_IT = w.run(OPR, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note') RETURNING id", (AIT, J({"said": "content"})))[0][0]
h1 = w.run(OPR, "SELECT h FROM core_stream_mark()")[0][0]
R21 = [AU, AIT, AU2]
ALL21 = {r[0] for r in w.rows("SELECT id FROM fact WHERE node = ANY(%s::uuid[])", (R21,))}
HIDDEN = {DETAIL, REFUSED, WOTHER, NOKIND, RUN2} | set(RES.values())
CORE21 = {r[0] for r in w.rows("SELECT id FROM fact WHERE node = ANY(%s::uuid[]) AND source = 'core'", (R21,))}
direct = lambda who, ns=R21: {r[0] for r in w.run(who, "SELECT id FROM fact WHERE node = ANY(%s::uuid[])", (ns,))}
def page(who, ns=R21, kinds=None):                      # what a page shows: every fact of the nodes that the caller may read, as it is shown
    return {f["id"]: f for n in ns for r in w.run(who, "SELECT facts FROM core_node_page(%s, NULL, %s::text[], 1000)", (n, kinds)) for f in r[0] or []}
stream = lambda who, ns=R21: {r[0] for r in w.run(who, "SELECT id FROM core_stream(%s, %s, %s, 0, %s::uuid[], 1000)", (h0, h1, t0, ns))}
stream_all = lambda who: {r[0] for r in w.run(who, "SELECT id FROM core_stream(%s, %s, %s, 0, NULL, 1000)", (h0, h1, t0))}
C.add("run records, setup: every planted fact is in the stream's window (the change holder reads them all through core_stream)", stream(OPR) == ALL21, (len(stream(OPR)), len(ALL21)))
C.add("run records, setup: the see-only holder may see the automation and its item, may change neither",
      w.run(SEER, "SELECT core_may_see(%s), core_may_change(%s), core_may_see(%s), core_may_change(%s), core_may_see(%s)", (AU, AU, AIT, AIT, AU2))[0] == (True, False, True, False, False))
d, s, p = direct(SEER), stream(SEER), page(SEER)
C.add("run records (a) a see-only holder of an Automation reads its run record on the page, whether all is asked for or runs only",
      RUN in p and set(page(SEER, kinds=["run"])) == {RUN}, (sorted(p), sorted(page(SEER, kinds=["run"]))))
C.add("run records (a) ...as written: source worker, by the worker's identity, the body whole",
      RUN in p and (p[RUN]["source"], str(p[RUN]["by"]), p[RUN]["body"]["kind"], p[RUN]["body"]["state"], p[RUN]["body"]["reason"]) == ("worker", WK, "run", "failed", "refused"), p.get(RUN))
C.add("run records (a) ...and it is no fact: neither the table of facts nor core_stream has it, for them or for the change holder",
      not {RUN, RUN2} & (d | s | direct(OPR) | stream(OPR) | stream_all(OPR)))
C.add("run records (b) the see-only holder does not read the item's run-detail (on the page, directly, through core_stream)", DETAIL not in d | s | set(p))
C.add("run records (b) ...nor the worker's refused record on the item, a non-run worker fact on the automation, or 'run' outside body.kind",
      not ({REFUSED, WOTHER, NOKIND} & (d | s | set(p))), sorted({REFUSED, WOTHER, NOKIND} & (d | s | set(p))))
C.add("run records (b) ...nor any reserved source with a kind:run body (queue, sign, erase, consent-used, brain-api:loop-cap)",
      not (set(RES.values()) & (d | s | set(p))), {k: v in (d | s | set(p)) for k, v in RES.items()})
C.add("run records (b) ...nor the change record (source core)", not (CORE21 & (d | s | set(p))))
C.add("run records (a+b) exactly: the see-only holder reads the content notes both ways, on the page the run record too, and nothing else",
      d == s == {NOTE_AU, NOTE_IT} and set(p) == {RUN, NOTE_AU, NOTE_IT}, (sorted(d), sorted(s), sorted(p)))
C.add("run records (c) a run record that is there, on an automation the caller cannot see, stays hidden: on the page, directly, through core_stream on it, through the whole stream",
      RUN2 in page(OPR, [AU2]) and not page(SEER, [AU2]) and not direct(SEER, [AU2]) and not stream(SEER, [AU2]) and RUN2 not in stream_all(SEER))
C.add("run records (c) a caller with no grant reads no fact of these nodes, on the page nor both ways", not page(NOB) and not direct(NOB) and not stream(NOB))
C.add("run records: the change holder still reads every fact: run-detail, reserved, change record; on the page the run records too",
      direct(OPR) == ALL21 and HIDDEN | CORE21 <= ALL21 | {RUN2} and set(page(OPR)) == ALL21 | {RUN, RUN2})
shut = lambda who, t: own(who, "SELECT 1 FROM %s LIMIT 1" % t).startswith("refused")
C.add("run records: the tables they are kept in are closed to every caller, the change holder and the worker too", all(shut(x, t) for x in (SEER, NOB, OPR, WK) for t in ("run", "run_kept", "fact_all")))
C.add("run records: the see-only holder cannot write a run record: as a plain fact (reserved source) or through core_worker_record",
      own(SEER, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'worker')", (AU, J({"kind": "run", "state": "done"}))).startswith("refused")
      and own(SEER, "SELECT core_worker_record(%s, %s::jsonb)", (AU, J({"kind": "run", "state": "done"}))).startswith("refused"))
C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and one("SELECT core_closure_check()") == 0)
finish("hostile", C, "walls at 10,000 people: %d of %d hostile statements harmless, %d of %d rightful succeed (the fixture's list a9b-2); naive reads by 20 callers equal an independent walk" %
       (sum(H), len(H), sum(R), len(R)), dict(adaptations=ADAPT, cast=dict(victim="person 1", teammate="person 2", outsider="person 9000")),
       "the core-people fixture at 10,000 people; every statement plain SQL by role core_app, most with NO access condition (that is the point: the walls alone must hold); "
       "the list is shared/stand/fixtures/hostile/a9b-2.jsonl, verified by SHA-256, run with the mechanical rewrites listed under adaptations; no cost measured here")
