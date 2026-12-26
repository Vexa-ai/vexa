"""What each operation of the core reads when the history behind it is ten times as long.

One brain gets an ordinary history that its people see: a record edited many times, facts on it, records filed in one collection, grants given
and ended, a group people joined and left, versions of a package, an automation with its runs. Each operation is counted, then the history grows
tenfold, and it is counted again. An operation passes when it reads no more than twice the pages it read before, and 50. What must grow (its
answer is the history) is named in GROWS with the reason; what grows and should not is named in KNOWN until it is repaired, and one that no
longer does must leave the list. For each one that grew, the statements inside it that grew are printed.
It needs pg_stat_statements in shared_preload_libraries and pg_stat_statements.track = all. GROWTH_H sets the first length (200)."""
import json, os, re, sys, time
from lib import *
J = json.dumps
H = int(os.environ.get("GROWTH_H", "200")); DB = "core_growth"; C = Checks(); T0 = time.time()
w = World(DB); su = w.su; su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"); su.execute("ALTER DATABASE %s SET track_functions = 'all'" % DB); w.app.close(); w.app = app_conn(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A, B, X = (w.person(9902 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("Ana", "Bo", "Xi")))
def mk(who, body, *folders):
    n = w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
    for f in folders: w.link(who, n, f, IN)
    return n
box, team, rec, queue = mk(A, {"kind": "Collection", "name": "box"}), mk(A, {"kind": "Group", "name": "team"}), mk(A, {"kind": "Note", "name": "much edited", "n": 0}), mk(A, {"kind": "Queue", "name": "queue"})
w.link(A, rec, box, IN); w.link(A, A, team, MEMBER); w.link(A, team, box, SEE); plain = mk(A, {"kind": "Note", "name": "plain"}, box)
def release(v, runs=True):
    s = "setup:Notes:%d" % v; rel = "Notes@%d.0.0" % v; see = [{"kind": "see", "holder": ALL}]
    return [{"package": "Notes", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": "Notes", "version": v, "shape": "Setup/1"}, "grants": see},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": "Notes", "version": "%d.0.0" % v, "digest": rel, "types": [], "names": {}, "members": [], "public": [], "contributions": [], "uses": {}}, "grants": see},
        {"key": "installed:notes", "body": {"kind": "Installed", "package": "Notes", "version": "%d.0.0" % v, "release": rel, "digest": rel}, "grants": see}] + [
        {"key": "notes:%d" % i, "body": {"kind": "Page", "name": "note %d" % i, "v": v if i < 3 else 0}, "links": [{"kind": "in", "dst_key": s}]} for i in range(10) if runs or i != 9]}]
WHOLE = "SELECT core_apply(%s::json, only_these => ARRAY['new', 'changed', 'gone', 'gains', 'loses'])"
version = 1; w.run(OP, WHOLE, (J(release(1)),)); note = lambda i: str(w.one("SELECT node FROM fact WHERE source = 'core' AND body->>'op' = 'node.create' AND body->>'key' = 'notes:%d'" % i))
w.run(OP, "SELECT core_worker_ensure()"); WK = str(w.one("SELECT core_worker()"))
job = note(9)   # the record a release ends: runs lie on it as on an automation
w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"kind\": \"loop-cap\", \"limit\": 1000000}', 'mcp')", (job,))

auto = mk(OP, {"kind": "Automation", "name": "auto"}); w.link(OP, WK, auto, CHANGE); work_of = lambda t: J({"kind": "Work", "automation": auto, "trigger": t, "input": {}})
def started(trigger):
    w.run(WK, "SELECT core_run_queue(%s, %s)", (auto, work_of(trigger))); return w.run(WK, "SELECT item::text, lease::text FROM core_run_claim(60, true)")[0]
def grow(a, b):
    """the history from a to b, each part by the calls people and the worker use"""
    global version
    n = b - a; many = lambda who, sql, *p: w.run(who, sql, p)
    for who, r in ((A, rec), (OP, job)):
        su.execute("SELECT set_config('core.caller', %s, false)", (who,))
        su.execute("DO $$BEGIN FOR i IN %d..%d LOOP UPDATE public.node SET body = (body::jsonb || jsonb_build_object('n', i))::text, rev = rev + 1 WHERE id = '%s'; END LOOP; END$$" % (a + 1, b, r))
        many(who, "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'note', 'n', g), 'mcp' FROM generate_series(1, %s) g", r, n)
    su.execute("SELECT set_config('core.caller', '', false)")
    su.execute("SET session_replication_role = replica")
    su.execute("INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'run', 'state', 'done', 'n', g), 'worker', %s FROM generate_series(1, %s) g", (job, B, n))
    su.execute("SET session_replication_role = origin")
    ids = [x[0] for x in many(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'name', 'c' || g, 'n', g)::text)::text FROM generate_series(%s::int, %s::int) g", a + 1, b)]
    many(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", box, ids)
    many(A, "INSERT INTO link (src, dst, kind, until) SELECT %s, x::uuid, CASE WHEN i %% 2 = 0 THEN 2 ELSE 3 END, CASE WHEN i %% 4 < 2 THEN now() + interval '1 day' END FROM unnest(%s::text[]) WITH ORDINALITY u(x, i)", B, ids)
    many(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 40 FROM unnest(%s::text[]) x", rec, ids)
    for x in ids[:n // 5]: w.run(A, "SELECT core_end(%s, 'person')", (x,))
    for i in range(n // 10):   # grants that ran out, on one record
        who = mk(X, {"kind": "Identity", "name": "i%d" % (a + i)}) if False else B
        w.run(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (who, plain)); w.link(A, who, plain, SEE, "2099-01-01")
        w.run(B, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent', 'member', 'group', %s::text, 'until', (now() + interval '1 hour')::text), 'consent')", (B, team))
        w.run(A, "SELECT core_member_add(%s, %s)", (B, team)); w.unlink(A, B, team, MEMBER)
    work = [x[0] for x in many(A, "SELECT core_node_new(json_build_object('kind', 'Work', 'automation', %s::text, 'trigger', 'fact/' || g)::text)::text FROM generate_series(%s::int, %s::int) g", job, a + 1, b)]
    many(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", queue, work)
    for x in work:
        it, le, _ = w.run(A, "SELECT * FROM core_claim(%s, 60)", (queue,))[0]; w.run(A, "SELECT core_done(%s, %s, '{\"ok\": true}')", (it, le))
    for g in range(a, b): x = started("fact/%d" % g); w.run(WK, "SELECT core_worker_record(%s, %s)", (auto, J({"kind": "run", "state": "done", "items": 1, "item": x[0]}))); w.run(WK, "SELECT core_run_done(%s, %s, '{}')", x)
    for _ in range(max(n // 40, 1)): version += 1; w.run(OP, WHOLE, (J(release(version)),))
    many(A, "SELECT core_cap_charge(%s, 'loop-changes-1') FROM generate_series(1, %s)", job, n)
    for _ in range(40):
        if not su.execute("SELECT count(*) FROM search_pending").fetchone()[0]: break
        with As(w.app, OP) as x: x.execute("SELECT * FROM core_search_drain(500, 2000)")
    su.execute("VACUUM ANALYZE")

GROWS = {"an old wording, from the newest back": "undoes one edit after another", "counts by field": "its answer is a count of the history", "sum over a folder": "its answer is a sum over the folder"}
KNOWN = {"join", "a step of a walk", "one kind of its facts", "newest facts", "ends of links", "last wording but one", "find a kind nobody has", "find words",
         "find words nobody wrote", "find by a field", "search", "newest records", "the next release, looked at", "a release that ends a record, looked at"}
k = lambda: "k%d" % time.perf_counter_ns()
def fresh(*folders): return mk(A, {"kind": "Card", "name": "new"}, *folders)
def ops():
    """name -> (what comes before and is not counted, the operation on it)"""
    one = lambda who, sql, *p: (lambda _=None: w.run(who, sql, p)); FIND = "SELECT * FROM core_find(%s, %s, %s::jsonb, %s, NULL, NULL, false, NULL, false, 50, 1000)"
    hi = w.one("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric"); lo = hi - 20
    new = lambda *f: (lambda: fresh(*f)); ids = [rec, plain, job]
    def leased():
        x = fresh(queue); it, le, _ = w.run(A, "SELECT * FROM core_claim(%s, 60)", (queue,))[0]; return it, le
    def consented():
        w.act(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (B, team))
        w.run(B, "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent', 'member', 'group', %s::text, 'until', (now() + interval '1 hour')::text), 'consent')", (B, team))
    return {
        "a new record": (None, lambda _: fresh()), "a new record at a key": (None, one(A, "SELECT * FROM core_node_key(%s, %s)", k(), J({"kind": "Card"}))),
        "edit": (None, one(A, "UPDATE node SET body = (body::jsonb || '{\"m\": 1}')::text, rev = rev + 1 WHERE id = %s", rec)),
        "a fact": (None, one(A, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"kind\": \"note\"}', 'mcp')", rec)),
        "file in a full folder": (new(), lambda n: w.link(A, n, box, IN)), "take out of a full folder": (new(box), lambda n: w.unlink(A, n, box, IN)),
        "a grant on a much written record": (lambda: w.run(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (X, rec)), lambda _: w.link(A, X, rec, SEE)),
        "that grant taken back": (None, one(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", X, rec)),
        "a grant to a full group": (new(), lambda n: w.link(A, team, n, SEE)),
        "change taken from a busy writer": (lambda: (lambda n: (w.link(A, B, n, CHANGE), w.link(B, X, n, SEE), n)[2])(fresh()), lambda n: w.unlink(A, B, n, CHANGE)),
        "a link of a rel": (new(), lambda n: w.link(A, n, rec, 40)),
        "end": (new(box), lambda n: w.run(A, "SELECT core_end(%s, 'person')", (n,))), "end a much written record": (None, one(A, "SELECT core_end(%s, 'person')", rec)),
        "bring it back": (None, one(A, "SELECT core_unend(%s, 'person')", rec)), "ends going down": (None, one(WK, "SELECT core_end_cascade(100)")),
        "join": (consented, one(A, "SELECT core_member_add(%s, %s)", B, team)), "leave": (lambda: (consented(), w.run(A, "SELECT core_member_add(%s, %s)", (B, team))), lambda _: w.unlink(A, B, team, MEMBER)),
        "grants that ran out": (None, one(WK, "SELECT * FROM core_lapse_due(100)")), "a lock before links": (None, one(A, "SELECT core_kind_locks(ARRAY[2,5]::smallint[], ARRAY[%s]::uuid[])", rec)),
        "who may see": (None, one(B, "SELECT core_may_see(%s)", rec)), "may change": (None, one(A, "SELECT core_may_change(%s)", rec)), "my groups": (None, one(A, "SELECT core_groups()")),
        "a right asked before": (None, one(A, "SELECT * FROM core_may('add', %s, %s, 2)", B, rec)), "grants of a record": (None, one(A, "SELECT * FROM core_grant_list(%s, true, false, NULL, NULL, NULL, 50)", plain)),
        "links of a record": (None, one(A, "SELECT * FROM core_link_list(%s, NULL, NULL, NULL, NULL, NULL, 50, false)", rec)), "a step of a walk": (None, one(A, "SELECT * FROM core_walk_step(%s, 5::smallint, false, NULL, 50, 1000)", box)),
        "a page of a record": (None, one(A, "SELECT * FROM core_node_page(%s, NULL, NULL, 50)", rec)), "one kind of its facts": (None, one(A, "SELECT * FROM core_node_page(%s, NULL, ARRAY['stage'], 50)", rec)),
        "newest facts": (None, one(A, "SELECT * FROM core_last_facts(%s::uuid[], ARRAY['stage'], 200)", ids)), "ends of links": (None, one(A, "SELECT * FROM core_node_ends(%s::uuid[], 100000, ARRAY['stage'], 200)", ids)),
        "heads": (None, one(A, "SELECT * FROM core_node_heads(%s::uuid[])", ids)), "an old wording, from the newest back": (None, one(A, "SELECT * FROM core_body_at(%s, 2)", rec)),
        "last wording but one": (None, one(A, "SELECT * FROM core_body_at(%s, (SELECT rev - 1 FROM node WHERE id = %s))", rec, rec)), "when it ended": (None, one(A, "SELECT core_ended_at(%s)", rec)),
        "find a kind": (None, one(A, FIND, "Card", None, None, None)), "find a kind nobody has": (None, one(A, FIND, "Nothing", None, None, None)), "find a rare record in a full folder": (None, one(A, FIND, "Note", None, None, box)),
        "find words": (None, one(A, FIND, None, "plain", None, None)), "find words nobody wrote": (None, one(A, FIND, None, "zebra", None, None)),
        "find by a field": (None, one(A, FIND, "Card", None, J({"all": [{"path": "record.name", "op": "eq", "value": "c7"}]}), None)),
        "find sorted": (None, one(A, "SELECT * FROM core_find_sorted('Card', NULL, NULL, NULL, NULL, NULL, false, 'record.n', NULL, NULL, NULL, NULL, true, 20, 5000)")),
        "search": (None, one(A, "SELECT core_search('plain', 20)")), "newest records": (None, one(A, "SELECT core_list(NULL, 50)")),
        "sum over a folder": (None, one(A, "SELECT * FROM core_sum(%s, 5::smallint, false, 'n', NULL, 'Card')", box)),
        "counts by field": (None, one(A, "SELECT core_tally('Card', NULL, NULL, NULL, NULL, NULL, '[]'::jsonb, 1000, 5000, 100)")),
        "tools": (None, one(A, "SELECT * FROM core_landed_tools()")), "tools declared": (None, one(A, "SELECT * FROM core_declared(%s)", ALL)), "what is declared": (None, one(OP, "SELECT * FROM core_declarations()")),
        "a window of changes": (None, one(A, "SELECT * FROM core_stream(%s, %s, now(), 0, NULL, 1000)", lo, hi)), "a part of a window": (None, one(A, "SELECT * FROM core_stream_part(%s, 0, 9000000000, NULL, 1000)", lo)),
        "changes named": (None, one(A, "SELECT * FROM core_stream_changes(%s, 1000)", lo)), "where a window ends": (None, one(A, "SELECT core_stream_cut(%s, 0, 1000)", lo)), "top of the stream": (None, one(A, "SELECT * FROM core_stream_top(%s, 1000)", lo)),
        "did tools move": (None, one(OP, "SELECT core_tools_moved(%s, %s)", lo, hi)), "settings": (None, one(A, "SELECT * FROM core_settings()")), "a use counted": (None, one(A, "SELECT core_cap_charge(%s, 'loop-changes-1')", job)),
        "find a key": (None, one(A, "SELECT core_key_find('installed:notes', NULL)")), "learn a key": (None, one(OP, "SELECT core_key_learn('installed:notes', %s)", OP)),
        "vouch": (None, one(OP, "SELECT core_vouch(%s, (SELECT rev FROM node WHERE id = %s))", job, job)), "a receipt": (None, one(A, "SELECT core_receipt(gen_random_uuid()::text, repeat('a', 64), '[]')")),
        "a tool session": (None, one(A, "SELECT core_tool_session_new()")), "words put in the search": (new(box), lambda n: w.run(OP, "SELECT * FROM core_search_drain(50, 1000)")),
        "queue a run": (None, lambda _: fresh(queue)), "claim": (None, one(A, "SELECT * FROM core_claim(%s, 1)", queue)), "claim in order": (new(queue), one(A, "SELECT * FROM core_claim_in_order(%s, 1)", queue)),
        "renew": (leased, lambda x: w.run(A, "SELECT core_renew(%s, %s, 60)", x)), "done": (leased, lambda x: w.run(A, "SELECT core_done(%s, %s, '{}')", x)), "give back": (leased, lambda x: w.run(A, "SELECT core_release(%s, %s)", x)),
        "a run queued": (None, lambda _: w.run(WK, "SELECT core_run_queue(%s, %s)", (auto, work_of(k())))), "a run taken": (None, one(WK, "SELECT * FROM core_run_claim(1, true)")),
        "a run held": (lambda: started(k()), lambda x: w.run(WK, "SELECT core_run_renew(%s, %s, 60)", x)), "a run ended": (lambda: started(k()), lambda x: w.run(WK, "SELECT core_run_done(%s, %s, '{}')", x)),
        "what a run says": (None, one(WK, "SELECT core_worker_record(%s, '{\"kind\": \"run\", \"state\": \"done\", \"items\": 1}')", auto)),
        "an automation's last run": (None, one(OP, "SELECT * FROM core_last_facts(ARRAY[%s]::uuid[], ARRAY['run'], 100)", auto)), "an automation's runs": (None, one(OP, "SELECT * FROM core_runs_of(%s, 50)", auto)),
        "old runs let go": (None, one(WK, "SELECT core_runs_end(100)")),
        "a release that changes nothing, looked at": (None, one(OP, "SELECT core_apply(%s::json, only_try => true)", J(release(version)))),
        "the next release, looked at": (None, one(OP, "SELECT core_apply(%s::json, only_try => true)", J(release(version + 1)))),
        "a release that ends a record, looked at": (None, one(OP, "SELECT core_apply(%s::json, only_try => true)", J(release(version + 1, False)))),
        "account rights": (None, one(OP, "SELECT core_account_rights(%s, '[]'::jsonb)", A)), "who is an identity": (None, one(OP, "SELECT count(*) FROM core_identities()"))}

STATS = """SELECT toplevel, queryid, regexp_replace(query, '\\s+', ' ', 'g'), calls, shared_blks_hit + shared_blks_read, wal_records FROM pg_stat_statements s
            JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = current_database() AND query NOT LIKE '%%pg_stat_statements%%'"""
def count():
    out = {}; su.execute("SELECT pg_stat_statements_reset()")   # a server without it stops the test here, and says so
    for name, (before, act) in ops().items():
        try:
            for turn in range(2):   # the first turn fills the caches and plans
                x = before() if before else None
                su.execute("SELECT pg_stat_statements_reset()"); act(x)
            rows = su.execute(STATS).fetchall()
            out[name] = (sum(r[4] for r in rows if r[0]), {r[1]: (r[2], r[3], r[4]) for r in rows if not r[0]})
        except Exception as e: out[name] = ("not run: " + str(e).split("\n")[0][:160], {})
    return out
grow(0, H); one_ = count(); print("history of %d counted after %.0f s" % (H, time.time() - T0), flush=True)
grow(H, 10 * H); ten = count(); print("history of %d counted after %.0f s" % (10 * H, time.time() - T0), flush=True)
grown = {}
for name, (a, sa) in one_.items():
    b, sb = ten[name]
    if isinstance(a, str) or isinstance(b, str): C.add(name + ": counted", False, a if isinstance(a, str) else b); continue
    ok = b <= 2 * a + 50; C.add("%s: %d -> %d pages%s" % (name, a, b, " (%s)" % GROWS[name] if name in GROWS and not ok else " (known)" if name in KNOWN else ""), ok != (name in KNOWN) or name in GROWS)
    if ok: continue
    grown[name] = (a, b)
    for q, (text, calls, pages) in sorted(sb.items(), key=lambda kv: -kv[1][2])[:14]:
        was = sa.get(q, ("", 0, 0))
        if pages > 2 * was[2] + 50: print("      %6d -> %6d pages, %4d -> %4d calls: %s" % (was[2], pages, was[1], calls, text[:330]))
api = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sql", "api_may.json")))["functions"]
w.app.close(); time.sleep(1.2); called = {r[0] for r in su.execute("SELECT funcname FROM pg_stat_user_functions WHERE calls > 0")}
missed = sorted({re.match(r"\w+", k).group(0) for k in api} - called); print("%d functions the API may call are in no operation here: %s" % (len(missed), ", ".join(missed)))
finish("growth", C, "%d of %d operations read more when the history is ten times as long" % (len(grown), len(one_)), {k: list(v) for k, v in grown.items()})
