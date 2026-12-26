"""The automations that a group's own package brings (sql/work/worker.sql core_group_automations, api/runs): the one worker runs them, beside the operator's.
  1 one package at two groups: each automation works on its own group's records and times, and reads nothing of the other
  2 the same where every group keeps its own box of a collection
  3 what may not run at a group is named, with why, when the package goes in, and the worker does not run it
  4 a package taken out, or a group that is over: nothing is queued any more, and what was queued does not run
  5 nobody in a group puts an automation in force by hand, or has one act, or so much as read, as somebody else
  6 a group that starts much holds up itself, not the group beside it
  6b what a later release gives and takes on a collection holds in the group's box of it
  7 a turn in which nothing happened costs the same whatever the number of groups, and writes nothing"""
import os, sys, time, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES
from release_written import *
sys.path.insert(0, os.path.join(REPO, "shared", "stand"))
from fixtures.limits import limits_record

from core.api.records import limits
from core.api.request import transaction
from core.api.runs import loading, queue, schedules, triggers, worker


def package(ver="1.0.0", each=False, name="Notes", autos=None, idle=False, more=()):
    """a release with a kind, a collection, an identity that may change it, and automations; none of it names a group. idle: its automations are left out, their
    identity stays"""
    low = name.lower(); st = "setup:%s/%s" % (low, ver); rel = "%s@%s" % (name, ver); n = [int(x) for x in ver.split(".")]
    inside = [{"kind": "in", "dst_key": st}]; seen = [{"kind": "see", "holder": ALL}]; box = "@seed:collection:%s/inbox" % low
    autos = autos if autos is not None else {
        "mark": {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]},
        "round": {"trigger": {"every": 60, "for_each": {"kind": "Memo"}}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}}
    first = "automation:%s/%s" % (low, next(iter(autos), "none")); who = "@identity:" + first; identity = "automation-identity:@seed:" + first
    recs = [
        {"key": st, "body": {"kind": "Setup", "shape": "Setup/1", "name": name, "version": n[0] * 10000 + n[1] * 100 + n[2], "owns": [identity] if autos else [], "holds": [who] if autos else []}, "links": [], "grants": seen},
        {"key": "kind:%s/memo" % low, "body": {"kind": "Kind", "name": "Memo", "shape": "Kind/2", "mode": "refuse", "fields": {"line": {"required": True}}}, "links": inside, "grants": seen},
        {"key": "collection:%s/inbox" % low, "body": dict({"kind": "Collection", "name": "Inbox"}, **({"each": True} if each else {})), "links": inside, "grants": [{"kind": "see" if each else "change", "holder": ALL}, *([{"kind": "change", "holder_key": who}] if autos else [])]},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": name, "version": ver, "digest": rel, "types": ["Memo"], "names": {"Kind": ["Memo"]}, "members": [], "public": [], "contributions": [], "uses": {}}, "links": [], "grants": seen},
        {"key": "installed:" + low, "body": {"kind": "Installed", "package": name, "version": ver, "release": rel, "digest": rel}, "links": [], "grants": seen}]
    if autos: recs.append({"key": identity, "body": {"kind": "Identity", "automation": "@seed:" + first, "shared": ["@seed:automation:%s/%s" % (low, k) for k in autos]}, "links": [], "grants": []})
    recs += [{"key": "automation:%s/%s" % (low, k), "body": dict({"kind": "Automation", "name": "%s.%s" % (low, k), "run_as": who, "scope": box}, **b), "links": inside, "grants": []} for k, b in autos.items() if not idle]
    return {"package": name, "scope": "all", "version": ver, "uses": {}, "records": recs + list(more)}


def main():
    B = Brain("core_group_automations"); w = B.w; ana, ben, eve = B.people
    def connect():
        if B.pool: B.pool.close()
        B.pool = postgres.pool = ConnectionPool(dsn("core_group_automations", "core_app", APP_PW), min_size=2, max_size=8, open=True, kwargs={"prepare_threshold": 0})
    connect(); keys.OPERATOR = B.op
    for k, b in (("worker:queue", {"kind": "Collection"}), ("worker:automations", {"kind": "Collection"}), ("worker:stops", {"kind": "Collection"}), ("operator:limits", limits_record())): B.node(B.op, k, b)
    B.write(B.op, [{"op": "link", "src": ALL, "dst": B.id("operator:limits"), "kind": "see"}])
    w.run(B.op, "SELECT core_setting_set('worker_on', 'true')")

    def group(who, name):
        g = B.node(who, "place:" + name, {"kind": "Group", "name": name}); w.link(who, who, g, MEMBER); return g
    def ask(me, at, *releases, **how):
        how = how or {"only": ALL_CHANGES}
        try: return w.run(me, "SELECT core_apply(%s::json, looked_at => %s, only_try => %s, only_these => %s, at => %s)", (J(list(releases)), how.get("looked_at"), how.get("only_try", False), how.get("only"), at))[0][0]
        except psycopg.Error as e: return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary)
    well = lambda a: isinstance(a, dict) and not a["in_the_way"]
    at_key = lambda place, key: str(w.one("SELECT core_apply_id(core_keeper(%s), NULL, %s)", (place, key)))
    facts = lambda n, k: [str(r[0]) for r in w.rows("SELECT by FROM fact WHERE node = %s AND body->>'kind' = %s ORDER BY id", (n, k))]
    runs = lambda a: [(r[0], r[1]) for r in w.rows("SELECT said->>'state', (SELECT max(x->>'why') FROM jsonb_array_elements(notes) x WHERE x->>'op' = 'refused') FROM run WHERE automation = %s AND said IS NOT NULL ORDER BY seq", (a,))]
    work = lambda a: w.one("SELECT count(*) FROM run WHERE automation = %s", (a,))
    told_of = lambda who, a: w.run(who, "SELECT count(*) FROM core_last_facts(ARRAY[%s]::uuid[], ARRAY['run'], 100)", (a,))[0][0]

    wk = worker.Worker(B.op, tick=1.0); wk.L = types.SimpleNamespace(up=False, leader=True, alone=lambda: True)
    C.add("0 the worker runs here", wk.on() is True, wk.vals); wk.active = True
    def turn(run=True):
        for loop in (triggers.tick, schedules.tick, queue.tick):
            wk.changed = True; loop(wk)
        if run: wk.work()
    turn()
    def memo(who, place, key, low="notes"):
        n = B.node(who, key, {"kind": "Memo", "line": key}); B.write(who, [{"op": "link", "src": n, "dst": at_key(place, "collection:%s/inbox" % low), "kind": "in"}]); return n

    # ---- 1 and 2
    for part, each, name in (("1", False, "Notes"), ("2", True, "Boxed")):
        low = name.lower(); G, H = group(ana, "g" + part), group(ben, "h" + part)
        for who, g in ((ana, G), (ben, H)): a = ask(who, g, package(each=each, name=name)); C.add(part + " the package goes in, and all its automations run there", well(a) and not a.get("do_not_run"), a.get("do_not_run") if isinstance(a, dict) else a)
        turn(); wk.slots.clear()
        one, two = memo(ana, G, "one" + part, low), memo(ben, H, "two" + part, low); turn(); turn()
        his = {g: str(w.one("SELECT core_release_at(core_keeper(%s), %s, NULL)", (g, "@identity:automation:%s/mark" % low))) for g in (G, H)}
        C.add(part + " each record is marked once, by the identity of its own group's package", (facts(one, "marked"), facts(two, "marked")) == ([his[G]], [his[H]]), (facts(one, "marked"), facts(two, "marked"), his, wk.over, runs(at_key(G, "automation:%s/mark" % low))))
        wk.slots.clear(); wk.restored.clear(); wk.fe_pos.clear(); turn(); turn()
        C.add(part + " and gone through at its time", (facts(one, "seen"), facts(two, "seen")) == ([his[G]], [his[H]]), (facts(one, "seen"), facts(two, "seen"), runs(at_key(G, "automation:%s/round" % low))))
        C.add(part + " an identity sees nothing of the other group", not any(w.run(his[G], "SELECT core_may_see(%s)", (x,))[0][0] for x in (H, two, at_key(H, "collection:%s/inbox" % low), at_key(H, "automation:%s/mark" % low))))
        C.add(part + " nor do its people", not w.run(ben, "SELECT core_may_see(%s)", (one,))[0][0] and not w.run(ana, "SELECT core_may_see(%s)", (two,))[0][0])
        C.add(part + " its people see that it ran", ("done", None) in runs(at_key(G, "automation:%s/mark" % low)) and told_of(ana, at_key(G, "automation:%s/mark" % low)) == 1 and told_of(ben, at_key(G, "automation:%s/mark" % low)) == 0, runs(at_key(G, "automation:%s/mark" % low)))
        if part == "1": G1, H1 = G, H
        else: boxed = his[G]

    # ---- 3
    no = {"service": {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "request", "connection": "x", "call": "y", "as": "self", "args": {}}]},
          "web": {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "fetch_url", "url": {"copy": "record.line"}, "on": "record", "field": "text"}]},
          "hook": {"trigger": {"on": "fact", "kind": "Memo", "fact_kind": "hook"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]}}
    G = group(ana, "g3")
    for k, b in no.items():
        a = ask(ana, G, package(name="No" + k, autos={k: b}), only_try=True)
        said = a.get("do_not_run") if isinstance(a, dict) else None
        C.add("3 named with why: " + k, bool(said) and said[0]["key"] == "automation:no%s/%s" % (k, k) and len(said[0]["why"]) > 20, a)
    why = lambda b: w.one("SELECT core_not_at_a_group(%s::jsonb)", (J(b),))
    C.add("3 a list of triggers is judged whole", why({"scope": ana, "trigger": [{"on": "create", "kind": "Memo"}, {"on": "fact", "kind": "Memo", "fact_kind": "hook"}], "steps": []}) is not None and why({"scope": ana, "trigger": [{"every": 60}], "steps": []}) is None)
    C.add("3 a step inside another is judged too", why({"scope": ana, "trigger": {"every": 60}, "steps": [{"action": "set_field"}], "on_fail": [{"action": "request"}]}) is not None)

    # ---- 4
    mark = at_key(G1, "automation:notes/mark"); late = memo(ana, G1, "late"); turn(run=False)
    C.add("4 a record is queued", work(mark) == 2, work(mark))
    a = ask(ana, G1, package("1.1.0", idle=True)); C.add("4 a release without its automations goes in", well(a), a)
    turn(); C.add("4 what was queued before does not run", facts(late, "marked") == [] and work(mark) == 2, (facts(late, "marked"), runs(mark)))
    after = memo(ana, G1, "after"); wk.slots.clear(); turn(); turn(); C.add("4 and nothing more is queued, at no time either", work(mark) == 2 and facts(after, "marked") + facts(after, "seen") + facts(late, "seen") == [], (work(mark), wk.autos.keys()))
    a = ask(ana, G1, package("1.2.0")); again = memo(ana, G1, "again"); turn(); turn(); C.add("4 put back, it runs", well(a) and len(facts(again, "marked")) == 1, (a if not well(a) else "", facts(again, "marked"), runs(mark)[-2:]))
    hers = at_key(H1, "automation:notes/mark"); last = memo(ben, H1, "last"); turn(run=False); had = work(hers)
    B.write(ben, [{"op": "end", "id": H1, "reason": "over"}]); turn(); wk.slots.clear(); turn()
    C.add("4 a group that is over: what was queued does not run, and nothing more is queued", facts(last, "marked") == [] and facts(last, "seen") == [] and work(hers) == had, (facts(last, "marked"), runs(hers)[-2:]))
    C.add("4 the group beside it goes on", len(facts(again, "marked")) == 1 and mark in wk.autos and hers not in wk.autos)

    # ---- 5
    inbox = at_key(G1, "collection:notes/inbox"); st = at_key(G1, "setup:notes/1.2.0"); his = str(w.one("SELECT core_release_at(core_keeper(%s), '@identity:automation:notes/mark', NULL)", (G1,)))
    body = {"kind": "Automation", "name": "by hand", "run_as": his, "scope": inbox, "trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "byhand"}}]}
    try: mine = B.node(ana, "auto", body); B.write(ana, [{"op": "link", "src": mine, "dst": st, "kind": "in"}]); filed = True
    except errors.Fail as e: filed = e.msg
    try: B.write(ana, [{"op": "edit", "id": mark, "rev": w.one("SELECT rev FROM node WHERE id = %s", (mark,)), "body": body}]); edited = True
    except errors.Fail as e: edited = e.msg
    n = memo(ana, G1, "hand"); turn(); turn(); C.add("5 an automation written by hand does not run", facts(n, "byhand") == [] and mine not in wk.autos and len(facts(n, "marked")) == 1, (filed, edited, facts(n, "byhand")))
    print("5 filed into the setup by hand: %s; the package's own edited by hand: %s" % (filed, edited))
    G5 = group(eve, "g5")
    for says, change in (("somebody else's identity", {"run_as": boxed}), ("the group's keeper", {"run_as": str(w.one("SELECT core_keeper(%s)", (G1,)))}), ("a person", {"run_as": ana}), ("another group's collection", {"scope": inbox})):
        p = package(name="Bad", autos={"x": dict({"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "stolen"}}]}, **change)})
        a = ask(eve, G5, p); turn(); n = memo(ana, G1, "bait " + says)
        if well(a): m = memo(eve, G5, "own " + says, "bad")
        turn(); turn(); C.add("5 one that names %s does nothing" % says, facts(n, "stolen") == [] and (not well(a) or facts(m, "stolen") == []), (a, facts(n, "stolen")))
        print("5 %s: %s" % (says, [x["why"] for x in a["in_the_way"]] if isinstance(a, dict) else a) if not well(a) else "5 %s: %s" % (says, runs(at_key(G5, "automation:bad/x"))[-1:] or wk.over.get(at_key(G5, "automation:bad/x"))))

    hers = B.node(ana, "secret", {"kind": "Collection", "name": "ana's"}); plain_tx = transaction.tx; asked = set()
    def told(me, *a, **k): asked.add(str(me)); return plain_tx(me, *a, **k)
    every = {"trigger": {"every": 60, "for_each": {"kind": "Memo", "when": {"all": [{"path": "record.line", "op": "eq", "value": "yes"}]}}}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "stolen"}}], "run_as": ana, "scope": hers}
    B.write(ana, [{"op": "link", "src": B.node(ana, "secret memo", {"kind": "Memo", "line": "yes"}), "dst": hers, "kind": "in"}])
    a = ask(eve, G5, package(name="Reads", autos={"x": every})); C.add("5 one that acts as somebody of whom the group knows nothing does not go in, and nothing is said of what they may do", isinstance(a, tuple) and "none that a package made here" in a[2], a)
    a = ask(eve, G5, package(name="Reads", autos={"x": dict(every, run_as="@identity:automation:reads/x")})); C.add("5 nor of a collection the group does not see", isinstance(a, tuple) and "is no record here" in a[2], a)
    ok = package(name="Reads", autos={"x": {k: v for k, v in every.items() if k not in ("run_as", "scope")}, "y": {"trigger": {"on": "create", "kind": "Memo"}, "steps": every["steps"]}}); a = ask(eve, G5, ok); C.add("5 her own goes in", well(a), a); turn()
    loaded = {k for k in ("x", "y") if at_key(G5, "automation:reads/" + k) in wk.autos}
    for k in ("x", "y"):   # as if it had got past that: the database itself names no such automation as one that runs
        w.su.execute("SET session_replication_role = replica"); w.su.execute("UPDATE node SET body = (b2_json(body) || %s::jsonb)::text, rev = rev + 1 WHERE id = %s", (J({"run_as": ana, "scope": hers}), at_key(G5, "automation:reads/" + k))); w.su.execute("RESET session_replication_role")
    wk.dirty = True; wk.slots.clear(); turn(run=False); wk.slots.clear(); memo(ana, G1, "seen by ana"); wk.dirty = True; transaction.tx = told; turn(); turn(); transaction.tx = plain_tx
    C.add("5 the worker reads nothing as somebody else", loaded == {"x", "y"} and ana not in asked and not any(at_key(G5, "automation:reads/" + k) in wk.autos for k in loaded), (loaded, ana in asked, wk.over.get(at_key(G5, "automation:reads/x"))))

    # ---- 6
    J1, J2 = group(ana, "loud"), group(ben, "quiet")
    for who, g in ((ana, J1), (ben, J2)): ask(who, g, package(autos={"mark": {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]}}))
    turn(); was = loading.LIMS["chain_work_per_minute"]; wk.spent.clear(); w.join(ana, eve, J1); lots = []
    real = limits.read; limits.read = lambda: (dict(real()[0], chain_work_per_minute=5),) + tuple(real()[1:]); wk.limits()
    for i in range(8): lots.append(memo((ana, eve)[i % 2], J1, "lots%d" % i))
    calm = memo(ben, J2, "calm"); turn(); turn(); n = sum(len(facts(x, "marked")) for x in lots)
    C.add("6 of what a group starts in a minute, by whoever, no more is run than one starter may", n == 5, (n, was)); C.add("6 and the group beside it has its own share", len(facts(calm, "marked")) == 1)
    limits.read = real; wk.limits(); wk.spent.clear()

    # ---- 6b
    B1 = group(ana, "follow"); mk = {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]}
    a = ask(ana, B1, package(each=True, name="Follow", autos={"one": mk})); m1 = memo(ana, B1, "f1", "follow"); turn(); turn(); was = str(w.one("SELECT core_release_at(core_keeper(%s), '@identity:automation:follow/one', NULL)", (B1,)))
    b = ask(ana, B1, package("1.1.0", each=True, name="Follow", autos={"two": mk})); m2 = memo(ana, B1, "f2", "follow"); turn(); turn(); now_ = str(w.one("SELECT core_release_at(core_keeper(%s), '@identity:automation:follow/two', NULL)", (B1,)))
    C.add("6b an automation that a later release adds runs in the box that was there", well(a) and well(b) and facts(m1, "marked") == [was] and facts(m2, "marked") == [now_], (a if not well(a) else "", b if not well(b) else "", facts(m1, "marked"), facts(m2, "marked"), was, now_))
    has = lambda n: sorted((str(s), k) for s, k in w.rows("SELECT src, kind FROM link WHERE dst = %s AND kind IN (2, 3) AND until IS NULL AND src <> %s", (n, B1)))
    coll = at_key(B1, "collection:follow/inbox"); box = str(w.one("SELECT box FROM core_boxes WHERE of = %s AND place = %s", (coll, B1))); hand = str(w.one("SELECT core_keeper(%s)", (B1,)))
    C.add("6b the box is open to whom the collection is, and to the group", has(box) == has(coll) and (now_, 3) in has(box), (has(box), has(coll)))
    with w.su.transaction():
        w.su.execute("SELECT set_config('core.caller', %s, true)", (hand,))
        w.su.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (now_, box)); w.su.execute("SELECT core_boxes_follow(%s, core_boxes_let(%s))", (B1, B1))
        C.add("6b what somebody took on the box itself is not given again by a release that gives nothing new", (now_, 3) in has(coll) and w.su.execute("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (now_, box)).fetchone()[0] == 0)
        w.su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (now_, box)); let = w.su.execute("SELECT core_boxes_let(%s)", (B1,)).fetchone()[0]
        w.su.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (was, coll)); w.su.execute("SELECT core_boxes_follow(%s, %s)", (B1, J(let)))
    C.add("6b a right taken back on the collection is taken back on the box, and the group keeps its own", (was, 3) not in has(box) and has(box) == has(coll) and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (B1, box)) == 1, (has(box), has(coll)))

    # ---- 7
    said, plain = [0], transaction.tx
    def counted(caller): said[0] += 1; return plain(caller)
    def cost():
        connect()                                                       # a session that is closed has told all its counters
        for _ in range(3): turn()
        was = B.last(); said[0] = 0; transaction.tx = counted; t = time.perf_counter()
        try: turn()
        finally: transaction.tx = plain
        ms, wrote = round((time.perf_counter() - t) * 1000), B.last() != was
        # B.last() read the whole brain: its counters are told before the first count, so that only the turns stand between the two
        rows = lambda: (time.sleep(1.2), turn(), time.sleep(0.2), dict(w.rows("SELECT relname::text, coalesce(seq_tup_read, 0) + coalesce(idx_tup_fetch, 0) FROM pg_stat_user_tables")))[-1]
        w.su.execute("SELECT pg_stat_force_next_flush()"); told = [rows()]
        for _ in range(3): [turn() for _ in range(20)]; told.append(rows())
        a, b = min(zip(told, told[1:]), key=lambda p: sum(p[1].values()) - sum(p[0].values()))   # the database's own housekeeping reads too, now and then
        return {"transactions": said[0], "ms": ms, "wrote": wrote, "rows read": round(sum(b.values()) / 21 - sum(a.values()) / 21), "of": {k: round((b[k] - a[k]) / 21) for k in b if b[k] - a[k] > 20}, "automations": len(wk.autos)}
    few = cost()
    for i in range(int(os.environ.get("MANY", 200))):
        g = group(eve, "many%d" % i); a = ask(eve, g, package(name="Many", autos={"mark": {"trigger": {"on": "create", "kind": "Memo"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "marked"}}]}}))
        if not well(a): C.add("7 a package goes in", False, a); break
    many = cost(); print("7 a turn with nothing in it: few groups %s, many %s" % (few, many))
    C.add("7 a turn in which nothing happened reads as often with many groups as with few, and writes nothing", few["transactions"] == many["transactions"] and not few["wrote"] and not many["wrote"] and many["rows read"] < few["rows read"] + 20 and many["automations"] > few["automations"] + 50, (few, many))
    x = memo(eve, g, "one of many", "many"); said[0] = 0; transaction.tx = counted; turn(); transaction.tx = plain; C.add("7 and one record is marked once", facts(x, "marked") != [] and len(facts(x, "marked")) == 1, facts(x, "marked")); print("7 transactions for one record among many groups: %d" % said[0])


if __name__ == "__main__":
    main()
    finish("group_automations", C, "a group's own package runs its automations on that group's records, and nowhere else")
