"""The automations that are live: read, checked, and left out with a reason."""

import json
import time

from core.api.language import bounds
from core.api.language import check
from core.api.records import limits
from core.api.records import nodes as records_nodes
from core.api.records import search
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import chain as runs_chain
from core.api.runs import outcomes
from core.api.runs import state as runs_state
from core.api.runs import steps as runs_steps

EVERYONE = transaction.ALL   # "all": the Setups landed on it apply to everyone


class Loop(outcomes.Refused):   # a loop refuses the step: the run is refused, with the reason word loop
    pass


# the operator's Limits record, read again by limits() on each look at whether automations run; None: nothing starts
LIMS, CEILS = None, None


# the guard's reason, on both paths
ENDED = "the automation has ended, and its identity with it: an ended identity has no rights (C16), so nothing runs as it"


def by_operator(n):
    """The node's current revision was written by the operator or a member of the operator's group: the same test of the writer that the web
    routes use (writers.op_writer)."""
    return bool(n) and writers.op_writer(n.get("by"))


HELD: list = [frozenset()]   # the union of `holds` over the live Setups, read again by every load()


def holds(ss):
    """what the given Setups' bodies hold, together"""
    held = set()
    for b in ss.values():
        try: b = json.loads(b) if isinstance(b, str) else b
        except ValueError: continue
        if isinstance(b, dict) and b.get("kind") == "Setup" and isinstance(b.get("holds"), list):
            held |= {x for x in b["holds"] if isinstance(x, str)}
    return frozenset(held)


def listed(n, held=None):
    """A live Setup has the automation's identity (body.run_as) in `holds`, or the automation itself. A sealed automation's identity holds
    itself, so whoever lands a Setup may not change it, and b2_land_decls refuses it in `holds`; its Setup lists the Automation node
    instead."""
    held = HELD[0] if held is None else held
    return records_nodes.body_of(n).get("run_as") in held or n.get("id") in held


def sources(coll, live):
    """where automations are filed: with the worker's own, and in each live Setup (an install files a package's automations `in` its Setup)"""
    return [str(coll)] + sorted(live)


def held_by(op, src):
    """every record filed in src, page after page: a list cut short would lack an automation"""
    q = {"node": [src], "kind": ["in"], "dir": ["in"], "depth": ["1"], "lim": [str(LIMS["list_nodes"])]}; out = []
    while True:
        w = search.walk(op, q); out += w.get("results", [])
        if not w.get("cursor"): return out
        q["cursor"] = [w["cursor"]]


def installed(op, coll, a):
    """whether load() would list this automation now: a live Setup holds it, and it is filed in one of the sources"""
    ss = setups(op)
    if not listed(a, holds(ss)): return False
    with transaction.tx(op) as c:
        return bool(c.execute("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND kind = 5 AND dst = ANY (%s::uuid[]) AND (until IS NULL OR until > now()))",
                              (a["id"], sources(coll, ss))).fetchone()[0])


def at_groups(wid, one=None):
    """The automations that groups' own packages bring, or the one asked for, as the database holds them in force (core_group_automations):
    nodes like any other, with `place`, the group it holds for, `hand`, the identity that put it there and whose word counts for it in the
    operator's stead, and `why`, why it does not run at a group. Its body's scope is the group's own box where each keeps its own."""
    if not wid: return []   # the worker has no identity yet, so nothing is asked in its name
    with transaction.tx(wid) as c:
        rows = c.execute("SELECT id::text, rev, by::text, at, body, place::text, hand::text, scope, why FROM core_group_automations(%s)", (one,)).fetchall()
    out = []
    for i, rev, by, at, body, place, hand, scope, why in rows:
        try: b = json.loads(body)
        except ValueError: continue
        if scope: b["scope"] = scope
        out.append({"id": i, "rev": int(rev), "by": by, "at": at.isoformat(), "body": b, "place": place, "hand": hand, "why": why})
    return out


def unfit_at_a_group(n):
    """unfit() for a group's automation. It is in force by the database's own answer; `needs` raises no limit, for the record's ceilings are
    what the operator lets its own packages ask for"""
    bad = check.check_automation(records_nodes.body_of(n))
    if bad: return "contract refused: %s" % bad
    if n["why"]: return "at a group: %s" % n["why"]
    over = bounds.within(records_nodes.body_of(n), LIMS, {})
    return "limits: %s" % over if over else None


def unfit(n):
    """Why the worker does not load this automation, as its run fact's reason text; None: it loads. The body fails the check, the current
    revision is not the operator's, no live Setup lists it, or it is over the operator's Limits record. load() writes each once per revision
    and reason. A group's automation has its own (unfit_at_a_group)."""
    if n.get("hand"): return unfit_at_a_group(n)
    bad = check.check_automation(records_nodes.body_of(n))
    if bad: return "contract refused: %s" % bad
    if not by_operator(n): return "not the operator's: its current revision was written by another identity"
    if not listed(n): return UNINSTALLED   # only an automation that a live Setup lists runs
    over = bounds.within(records_nodes.body_of(n), LIMS, CEILS)
    return "limits: %s" % over if over else None


def run_as_of(autos):
    """The identities whose revisions are watched: those of the operator's automations. A group's is met by its own collections (groups_in)"""
    return {me for me in (records_nodes.body_of(a).get("run_as") for a in autos if not a.get("hand")) if isinstance(me, str)}


def record(op, node, body, cause):
    """A bookkeeping fact, source worker, under the item's cause; op is the worker's own identity (core_worker_record)."""
    runs_steps.act(op, [{"op": "fact", "node": node, "body": body, "source": "worker"}], cause)


class LiveSetup(str):
    """a live Setup's id, which callers read as the id; two are equal only at the same revision"""
    def __new__(cls, sid, rev):
        x = str.__new__(cls, sid); x.rev = int(rev); return x
    def __eq__(x, o): return str.__eq__(x, o) and getattr(o, "rev", None) == x.rev
    def __hash__(x): return hash((str(x), x.rev))


def live_ids(op):
    """The ids of the live Setups (landed on "all", not ended), each with its revision, one small read. window() compares them, since a
    landing's notice names the Setup and not "all", one landing may file its automations in the same transaction, and a package that keeps
    its Setup changes only the revision."""
    with transaction.tx(op) as c:
        return frozenset(LiveSetup(x[0], x[1]) for x in c.execute(
            "SELECT d.setup, n.rev FROM landed d JOIN node n ON n.id = d.setup WHERE d.scope = %s AND NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = d.setup)",
            (EVERYONE,)).fetchall())


def setups(op):
    """the live Setups, in one transaction as the operator (RLS: a Setup it may not see gives it nothing). Two small reads:
    landed on "all" (keyed by scope and name, one a name) and those Setup nodes by id (node's key), never a scan of node.
    -> {setup id: body}"""
    with transaction.tx(op) as c:
        ids = [str(x[0]) for x in c.execute(
            "SELECT d.setup FROM landed d WHERE d.scope = %s AND NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = d.setup)", (EVERYONE,)).fetchall()]
        return {str(i): b for i, b in c.execute("SELECT n.id, n.body FROM node n WHERE n.id = ANY (%s::uuid[])", (ids,)).fetchall()} if ids else {}


def load_key(op, ids):
    """{id: (rev, ended)} of the given nodes that the operator may see, one small read by key. load() depends on each automation's revision
    and end and on each run_as identity's; a fact on a node, such as a run fact, changes neither."""
    if not ids: return {}
    with transaction.tx(op) as c:
        return {str(r[0]): (int(r[1]), bool(r[2])) for r in c.execute(
            "SELECT n.id, n.rev, EXISTS (SELECT 1 FROM node_end e WHERE e.node = n.id) FROM node n WHERE n.id = ANY (%s::uuid[])",
            (sorted(ids),)).fetchall()}


WHOLE_EVERY = 1800.0   # seconds: a whole read now and then, as a check of the partial one; a difference is counted (LOADS differ)


def filed(op, srcs):
    """{source: (count, newest seq)} of the live `in` links into each source, one read of link_back: a source whose pair is unchanged
    files the same records as when it was walked"""
    with transaction.tx(op) as c:
        return {str(r[0]): (int(r[1]), int(r[2])) for r in c.execute(
            "SELECT dst, count(*), max(seq) FROM link WHERE dst = ANY (%s::uuid[]) AND kind = 5 AND (until IS NULL OR until > now()) GROUP BY dst",
            (srcs,)).fetchall()}


def walked(op, src):
    """the ids filed in src, in the order of the walk; a source that does not exist files nothing"""
    try: return [r["id"] for r in held_by(op, src)]
    except errors.Fail as f:
        if f.status == 404: return []
        raise


def kept(n):
    """what the memory keeps of a record: the node when it is an automation, False when it is something else"""
    return n if n and records_nodes.body_of(n).get("kind") == "Automation" else False


def read_whole(op, srcs):
    """Every source walked and every record filed in it read, one by one, as before there was a memory -> the memory: what each source
    files ({src: [ids]}), its links' pair (filed), and each record read ({id: node or False})."""
    mem = {"fp": filed(op, srcs), "ids": {}, "nodes": {}}
    for src in srcs:
        mem["ids"][src] = walked(op, src)
        for i in mem["ids"][src]:
            if i not in mem["nodes"]:
                n = records_nodes.node_or_none(op, i)
                if n: mem["nodes"][i] = kept(n)
    return mem


def read_part(op, srcs, mem):
    """The memory brought up to date by reading only what moved: a source whose links' pair moved is walked again, a new record is read,
    and an automation whose (rev, ended) moved is read again (load_key, one read by id). A record that is not an automation is not
    looked at again until its source moves or the whole read comes: one that an edit turns into an automation waits for the whole read
    (WHOLE_EVERY). -> a new memory, marked part"""
    fp = filed(op, srcs)
    ids = {src: (mem["ids"][src] if src in mem["ids"] and mem["fp"].get(src) == fp.get(src) else walked(op, src)) for src in srcs}
    nodes = {}
    all_ids = {i for v in ids.values() for i in v}
    autos = {i for i in all_ids if mem["nodes"].get(i)}
    now = load_key(op, autos)
    for i in sorted(all_ids):
        old = mem["nodes"].get(i)
        if old is False: nodes[i] = False; continue
        if old and now.get(i) == (int(old["rev"]), bool(old.get("ended"))): nodes[i] = old; continue
        n = records_nodes.node_or_none(op, i)
        if n: nodes[i] = kept(n)
    return {"fp": fp, "ids": ids, "nodes": nodes, "part": True}


def listed_of(mem, nodes=False):
    """the automations a memory lists, in the order of the sources and their walks, an ended one left out ->
    their nodes, or {id: (rev, ended)} to compare two memories"""
    out, seen = [], set()
    for src, ids in mem["ids"].items():
        for i in ids:
            n = mem["nodes"].get(i)
            if i in seen or not n or n.get("ended"): continue
            seen.add(i); out.append(n)
    return out if nodes else {n["id"]: (int(n["rev"]), bool(n.get("ended"))) for n in out}


UNINSTALLED = "not installed: no live Setup holds its identity"
NOT_LISTED = "the schedule could not list its nodes: "   # a for_each slot whose listing is refused, said on the automation


class Loading:

    def limits(s):
        """Reads the operator's Limits record (records/limits.py, kept true by the listener). Missing or invalid: False, and the worker
        starts nothing, so queued work waits; it is said once per reason in the log, and the counter `limits` is 0."""
        global LIMS, CEILS
        try: v, c, why = limits.read()
        except errors.Fail: return False   # busy: tried again on the next look, as with the settings
        with runs_state.CL: runs_state.C["limits"] = 0 if v is None else 1
        if v is None:
            if why != s.lim_why: print("worker: NOT RUNNING: %s (the operator's Limits record at %s)" % (why, limits.KEY), flush=True)
            s.lim_why = why; LIMS = CEILS = None; return False
        if s.lim_why is not None or LIMS is None: print("worker: Limits record read", flush=True)
        if (v, c) != (LIMS, CEILS):
            # an edited record: the automations are checked against it again
            with s.lk: s.why = s.why if s.dirty else "other"; s.dirty = True
        s.lim_why = None; LIMS, CEILS = v, c
        if time.monotonic() - s.pruned >= 60.0:   # starters with nothing in the last minute leave the per-minute table
            s.pruned = time.monotonic(); [s.per_minute(k) for k in list(s.spent)]
        return True

    # reading the automations
    def load(s, why="other"):
        """Reads again what moved since the last load (read_part), or everything when nothing is known yet, after a failed read, and every
        WHOLE_EVERY as a check (read_whole), and keeps the key of what it read. Counted, with its time and its reason, for /readyz. A read
        refused for now raises, and the last list is kept: a list without what was not read would lack an automation."""
        t0 = time.monotonic()
        try:
            with s.load_lk: return s._load()   # the triggers loop and the runners' guard both load: one at a time
        finally:
            with runs_state.CL: runs_state.LOADS["loads"] += 1; runs_state.LOADS["ms"] = round((time.monotonic() - t0) * 1000); runs_state.LOADS["reason"] = why

    def _load(s):
        try: live = s.listing()   # HELD and the live Setups, read again with the list
        except errors.Fail as f:
            errors.raise_busy(f)
            return   # the last list is kept, as after a failed walk
        srcs, mem = sources(s.coll, live), getattr(s, "mem", None)
        audit = mem is not None and time.monotonic() - getattr(s, "whole_at", 0.0) >= WHOLE_EVERY
        try:
            if mem is not None: mem = read_part(s.op, srcs, mem)
            if mem is None or audit: mem, part = read_whole(s.op, srcs), mem
        except errors.Fail as f:
            s.mem = None   # not known: the next load reads everything
            errors.raise_busy(f)
            return   # the last list is kept; the guard reads each automation again anyway
        with runs_state.CL:
            for k in ("whole", "partial", "differ"): runs_state.LOADS.setdefault(k, 0)
            runs_state.LOADS["partial" if mem.get("part") else "whole"] += 1
            if audit and listed_of(part) != listed_of(mem): runs_state.LOADS["differ"] += 1
        if not mem.get("part"): s.whole_at = time.monotonic()
        s.mem = mem; ns, out = listed_of(mem, nodes=True), {}
        grouped = at_groups(s.wid)
        s.known = {n["id"] for n in ns + grouped} | set(live)   # a link filed into a live Setup names it: read again
        for n in ns + grouped:
            # One that does not fit never fires and is never queued. It is refused loudly, once per revision and reason; a record edited
            # back and forth is refused again.
            why = unfit(n)
            if why:
                if s.over.get(n["id"]) != (n["rev"], why):
                    s.over[n["id"]] = (n["rev"], why); runs_state.bump("refused")
                    s.last_run(n["id"], {"automation_rev": n["rev"]}, n["id"], "refused", why, None,
                               runs_chain.item_cause(n["id"], n["rev"], n["id"], 1, chain=s.fresh("load:%s" % n["id"], s.op)))
                continue
            s.over.pop(n["id"], None); out[n["id"]] = n
        s.autos = out
        # the revisions this load read, so an edit after it differs, and the run_as identities' as they are read here
        s.idents = run_as_of(out.values())
        key = {n["id"]: (int(n["rev"]), bool(n.get("ended"))) for n in ns}
        try: key.update(load_key(s.op, s.idents - set(key)))
        except Exception: key = None   # unknown: the next window reads its facts instead
        s.key = key
        # A sealed automation's identity is made when the automation is loaded, so it can be granted what it reads before its first run.
        # It is looked at once a revision, and again at every whole read, so an identity erased under an unchanged revision is made again.
        made = {i: r for i, r in getattr(s, "sealed_at", {}).items() if i in out} if mem.get("part") else {}
        for a in list(out.values()):
            ab = records_nodes.body_of(a)
            if made.get(a["id"]) == a["rev"] or not (check.is_sealed(ab) and ab["run_as"] == writers.identity_of(s.op, a["id"])): continue
            try:
                _there = records_nodes.node_or_none(ab["run_as"], ab["run_as"]) or s.sealed(a["id"], ab["run_as"], runs_chain.item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("load:%s" % a["id"], ab["run_as"])))
                made[a["id"]] = a["rev"]
            except errors.Fail: runs_state.bump("errors")
        s.sealed_at = made

    def listing(s):
        """The live Setups, those landed on "all" that have not ended -> their ids; sets HELD, the union of their `holds`. An automation
        runs only when one of them lists it. The worker only refuses the others (unfit: "not installed"); it never ends an automation. The
        list is read from each live Setup's body."""
        ss = setups(s.op)
        HELD[0] = holds(ss); s.live = frozenset(ss)
        return set(ss)   # load() reads the automations that each files

    # from triggers to items
    @staticmethod
    def fresh(cid, by):
        """A new chain: an outside event (a person's write, a hook, a schedule slot) starts one."""
        return {"id": str(cid)[:200], "by": str(by), "seen": []}
