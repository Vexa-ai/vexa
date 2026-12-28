"""One run over many records: the records a schedule or a step names, a share at a time."""

import re

from core.api.language import automation_limits
from core.api.language import check
from core.api.language import compare
from core.api.language import forms
from core.api.language import pipeline as language_steps
from core.api.language import when
from core.api.limits import budget
from core.api.records import find
from core.api.records import keys as records_keys
from core.api.records import kinds as records_kinds
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.runs import chain as runs_chain
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs.step_kinds import step_values
from core.api.runs import step_kinds as runs_steps

PLACE = "find:"   # a place in a for_each listing: (PLACE + the page's find cursor, or PLACE alone for the first page; the offset in the page)


def place(pos):
    """fe_pos of a for_each listing -> (the page's find cursor or None, the offset in it); a place of any other form: (None, 0)"""
    if not (isinstance(pos, (tuple, list)) and len(pos) == 2 and isinstance(pos[0], str) and pos[0].startswith(PLACE)): return None, 0
    off = pos[1] if forms.is_int(pos[1]) and pos[1] >= 0 else 0
    return pos[0][len(PLACE):] or None, off


def is_fanout(t): return isinstance(t, dict) and "each_linked" in t


NEXT_CURSOR = re.compile(r"^(in|out):[0-9]{3,5}:[0-9a-f-]{36}$")   # a next item's links_after (fanout's cursor)


def next_step(ab, pg, lim):
    """A next item's input.next {step, after, n} -> the index of the step it runs, or None. The step must be a write_fact or set_field step
    of this automation, fanned out with items >= n (2 <= n, and n within the Limits record's fanout_items); `after` is a cursor of fanout's
    own form (dir:kind:uuid), or "" (from the first link)."""
    if not isinstance(pg, dict) or not forms.is_int(pg.get("step")) or not 0 <= pg["step"] < len(ab.get("steps") or []): return None
    x = ab["steps"][pg["step"]]
    if x.get("action") not in ("write_fact", "set_field") or not is_fanout(x.get("on")): return None
    el = x["on"]["each_linked"]
    if not (forms.is_int(pg.get("n")) and 2 <= pg["n"] <= min(el.get("items", 1), (lim or {}).get("fanout_items", 1))): return None
    if not (isinstance(pg.get("after"), str) and (pg["after"] == "" or NEXT_CURSOR.fullmatch(pg["after"]))): return None
    return pg["step"]


def fanout(me, t, ctx, op, cap=None, after=None):
    """each_linked {to, link, direction, kind, where?, items?} -> (ids, note, large, cursor): the nodes linked to `to` by that link kind in
    that direction whose body has that kind and every `where` field equal (a literal, compared as `when` compares eq). Read as run_as: a
    link or an end that run_as may not see is never listed, so the fan-out reaches only what run_as itself may see, and the core checks each
    write on them like any other (run_as needs change there).

    In link order, each node once, at most `cap` (when absent, the Limits record's fanout_nodes), starting after the link cursor `after`.
    note: None, "capped" (more matched than cap) or "unread" (fanout_reads reads of links, and more are left). cursor: where the next item
    starts (the last link taken when capped, the next unread link when unread), else None. large: ends too large to read in one answer
    (node_too_large), never written."""
    cap = loading.LIMS["fanout_nodes"] if cap is None else cap
    e = t["each_linked"]; src = runs_steps.resolve(e["to"], ctx, op)
    q = {"ends": ["1"], "link_kind": [str(e["link"])], "ends_kinds": [e["kind"]], "links_limit": ["200"], "facts_limit": ["1"]}
    out, large = [], []
    for _ in range(loading.LIMS["fanout_reads"]):
        if after: q["links_after"] = [after]
        try: n = records_nodes.get_node(me, str(src), q)
        except errors.Fail as f:
            if f.status == 404: raise outcomes.Refused("run_as may not see the each_linked node") from f
            raise   # 5xx: the run fails; another 4xx: the core refused
        for l in n.get("links") or []:
            if l.get("kind") != e["link"] or l.get("dir") != e["direction"] or l["id"] in out: continue
            if l.get("node_too_large"):
                if l["id"] not in large: large.append(l["id"])
                continue
            b = records_nodes.body_of(l.get("node") or {})
            if b.get("kind") != e["kind"] or not all(k in b and compare._cmp("eq", b[k], v) for k, v in (e.get("where") or {}).items()): continue
            out.append(l["id"])
            if len(out) > cap:
                return out[:cap], "capped", large, "%s:%s:%s" % (e["direction"], e["link"], out[cap - 1])
        after = n.get("links_next")
        if not after: return out, None, large, None
    return out, "unread", large, after


class FanOut:

    def for_each_nodes(s, a, fe, slot=0):
        """The nodes for_each_list picks (none when it is refused)."""
        return FanOut.for_each_list(s, a, fe, slot)[0]

    def for_each_list(s, a, fe, slot=0):
        """The nodes a for_each schedule runs on in this slot -> (nodes, None), or ([], (word, why)) when the listing is refused, which the
        caller says loudly; a read refused for now raises, and the place in the listing stays. They are nodes of fe.kind, visible to run_as,
        not ended, whose record meets fe.when and fe.due: in the automation's scope (a collection, at any depth), or with fe.space among the
        nodes that Group has change on, which include every node keyed in its key space. Everything is read as run_as, never as the
        operator. With space, run_as must be a member of that Group at any depth, so an automation reaches past its scope only through a
        membership someone gave it.

        One find a slot reads a page of the records themselves: the next list_nodes records of fe.kind in the scope or held by the space,
        oldest first, with no condition, so that its cost does not grow with what the condition leaves out. fe_match alone decides which
        go, at most for_each_nodes a slot (the automation's limits, automation_limits.effective). Each slot goes on share by share within one page,
        then at the next page by the find's cursor, and after the last page from the first again, so every matching node is met once a
        round and a record made during a round is met in it."""
        ab = records_nodes.body_of(a); me = ab["run_as"]; cur = s.fe_pos
        e, why = automation_limits.effective(ab, loading.LIMS, loading.CEILS)
        if why: return [], ("limits", "limits: %s" % why)   # the slot queues none, and schedules() says why
        most = e["for_each_nodes"]
        if fe.get("grant"): return s.for_each_granted(a, fe, me, e)
        try:
            if fe.get("space"):
                space = runs_steps.resolve(fe["space"], {"run_as": me}, s.op)
                # The groups of run_as come from core_groups, at any depth, not from a read of its own node: an Identity's node is granted
                # to the operator alone, so that read would answer 404 and refuse every for_each over a space.
                if space not in runs_steps.own_groups(me):   # ids only in the log; the run says the word
                    print("worker: schedule %s: run_as %s is not a member of the space %s" % (a.get("id"), me, space), flush=True)
                    return [], ("not_member", loading.NOT_LISTED + "run_as is not a member of the space")
                q = {"held_by": [str(space)], "held": ["change"]}
            # check.py allows it for event triggers only
            elif language_steps.is_account_scope(ab["scope"]): return [], ("scope", loading.NOT_LISTED + "an account scope is for event triggers only")
            else: q = {"in": [str(runs_steps.resolve(ab["scope"], {"run_as": me}, s.op))]}
            # a page is list_nodes as the worker reads it, never above find's own bound (which it refuses with 400)
            page = min(loading.LIMS["list_nodes"], budget.limit("list_nodes"))
            q.update(kind=[fe["kind"]], desc=["0"], lim=[str(page)], body_bytes=[str(min(loading.LIMS["get_bytes"], budget.limit("get_bytes")))])
            # The place in the listing is kept in this process (fe_pos); after a restart, Schedules.restore_each() rebuilds it.
            c, off = place(cur.get(a["id"]))
            try: f = find.find(me, dict(q, cursor=[c]) if c else q)
            except errors.Fail as x:
                errors.raise_busy(x)
                if not c: raise
                c, off = None, 0; f = find.find(me, q)   # a cursor that no longer reads: from the first
        except outcomes.Refused as x:   # a keyed space or scope that names nothing; the text goes to the log only
            print("worker: schedule %s: %s: %s" % (a.get("id"), type(x).__name__, getattr(x, "sqlstate", None) or ""), flush=True)
            return [], (type(x).__name__, loading.NOT_LISTED + type(x).__name__)
        except errors.Fail as x:
            errors.raise_busy(x)
            return [], ("walk_failed", loading.NOT_LISTED + "the find was refused (%s)" % getattr(x, "status", None))
        out, seen = [], {}
        for r in f.get("results", []):
            nid = r.get("id")
            if not nid or r.get("ended") or nid in out: continue
            b = records_nodes.body_of(records_nodes.node_or_none(me, nid) or {}) if r.get("left_out") else records_nodes.body_of(r)
            if b.get("kind") == fe["kind"] and FanOut.fe_match(s, me, fe, nid, b, seen, e): out.append(nid)
        off = off if off < len(out) else 0
        if off + most < len(out): cur[a["id"]] = (PLACE + (c or ""), off + most)   # this page has more: its next share in the next slot
        else: cur[a["id"]] = (PLACE + f.get("cursor", ""), 0)   # the next page; none: from the first again
        return out[off:off + most], None

    def for_each_granted(s, a, fe, me, e):
        """for_each.grant: the nodes of fe.kind among the records of each person grant_persons finds whose Grant is good now (grant_good,
        read once per person visited), with fe.when and fe.due. For the kind Person that is the person's own node; else the nodes of fe.kind
        `in` their own collections (own_space, last written by them), read as run_as. grant_owner is not asked here per node: the run asks
        it. A slot stops at for_each_nodes matches or at 2 x for_each_nodes + 8 persons visited, and keeps its place in fe_pos (the Grants'
        cursor, the person, the key, the find's cursor), so the next slot goes on from there. Past the last Grant it goes on from the first,
        once a slot."""
        cur = s.fe_pos; most, lst = e["for_each_nodes"], loading.LIMS["list_nodes"]
        pos = cur.get(a["id"])
        gc, pi, ki, ic = pos if isinstance(pos, tuple) and len(pos) == 4 else (None, 0, 0, None)
        try:
            try: ps, nxt = s.grant_persons(me, fe["grant"], gc)
            except errors.Fail as x:
                errors.raise_busy(x)
                if not gc: raise
                gc, pi, ki, ic = None, 0, 0, None; ps, nxt = s.grant_persons(me, fe["grant"])
            out, got, by, leads, visited, good, wrapped, start = [], set(), {}, {}, 0, None, False, (gc, pi)
            s.fe_by = by   # node -> its person: the item names it, the run checks it again
            keys = gp = None
            while len(out) < most:
                if pi >= len(ps):   # past the last Grant: from the first again, once a slot
                    if not nxt:
                        if wrapped: gc, pi, ki, ic = None, 0, 0, None; break
                        wrapped = True
                    gc, pi, ki, ic = nxt, 0, 0, None; ps, nxt = s.grant_persons(me, fe["grant"], gc); continue
                if wrapped and (gc, pi) == start: break   # round to where this slot began: the next slot starts here
                p = ps[pi]
                if good != p:   # a person this slot visits: their Grant, checked once
                    if visited >= 2 * most + 8: break   # a slot's reads stay in proportion to the persons it visits
                    visited += 1
                    if not s.grant_good(p, fe["grant"], me): pi, ki, ic = pi + 1, 0, None; continue
                    good = p
                if fe["kind"] == "Person":
                    n = records_nodes.node_or_none(me, p)
                    if n and not n.get("ended") and records_nodes.body_of(n).get("kind") == "Person" and s.fe_match(me, fe, p, records_nodes.body_of(n), leads, e) and p not in got:
                        out.append(p); got.add(p); by[p] = p
                    pi, ki, ic = pi + 1, 0, None; continue
                if keys is None or gp != p: (g, keys), gp = s.own_space(p, keys), p
                if ki >= len(keys): pi, ki, ic = pi + 1, 0, None; continue
                try: cid = records_keys.space_key_id(g, keys[ki])
                except (ValueError, TypeError): ki, ic = ki + 1, None; continue
                c = records_nodes.node_or_none(me, cid)
                if not c or str(c.get("by")) != p: ki, ic = ki + 1, None; continue
                q = {"kind": [fe["kind"]], "in": [cid], "lim": [str(lst if most - len(out) > lst else most - len(out))], "body_bytes": [str(loading.LIMS["get_bytes"])]}
                if ic: q["cursor"] = [ic]
                try: f = find.find(me, q)
                except errors.Fail as x:   # a cursor that no longer reads: that collection from its first
                    errors.raise_busy(x)
                    if ic: ic = None
                    else: ki += 1
                    continue
                for r in f.get("results", []):
                    nid = r.get("id")
                    if not nid or nid in got or r.get("ended"): continue
                    b = records_nodes.body_of(records_nodes.node_or_none(me, nid) or {}) if r.get("left_out") else records_nodes.body_of(r)
                    if b.get("kind") == fe["kind"] and s.fe_match(me, fe, nid, b, leads, e): out.append(nid); got.add(nid); by[nid] = p
                if f.get("cursor"): ic = f["cursor"]
                else: ki, ic = ki + 1, None
        except errors.Fail as x:
            errors.raise_busy(x)
            return [], ("walk_failed", loading.NOT_LISTED + "the find was refused (%s)" % getattr(x, "status", None))
        cur[a["id"]] = (gc, pi, ki, ic)
        return out, None

    def fe_match(s, me, fe, nid, b, leads, e):
        """The record b of node nid passes fe.when and fe.due; when a read for it is refused, it does not. A read refused for now raises."""
        ld = (fe.get("due") or {}).get("lead")
        try:
            return when.holds(fe.get("when"), {"record": b}) and \
                check.due(fe, b, lead=s.due_lead(me, fe["due"], nid, b, leads, e["due_lead_seconds"]) if isinstance(ld, dict) else None)
        except (outcomes.Refused, errors.Fail) as f:
            errors.raise_busy(f)
            return False

    def linked(s, me, src, dst, kind):
        """The link src -> dst of this kind is there, read as run_as (src's links out)."""
        n = records_nodes.node_or_none(me, src)
        return bool(n) and any(str(l.get("id")) == str(dst) and l.get("dir") == "out" and records_kinds.kind_of(l.get("kind")) == records_kinds.kind_of(kind)
                               for l in n.get("links") or [])

    def each(s, st, ctx, aid, item, cause, me, i=None):
        """write_fact or set_field on each node of an each_linked target, one write each as run_as. A node the core refuses, or whose
        set_field does not hold, is noted on the item and the others still get theirs; the step is refused only when every node was. One
        work item writes at most fanout_nodes nodes (its limits) over all its fan-out steps, on_fail included. Past that the rest is not
        written here and the item says so; it may go on in a next item (go_on)."""
        most = ctx["lim"]["fanout_nodes"]
        left = ctx.setdefault("fanout_left", most)
        if left <= 0:
            loading.record(s.wid, item, {"op": "fanout-capped", "written_at_most": most}, cause)
            s.go_on(st, ctx, aid, item, cause, i, ctx.get("next_after") or ""); return   # none written here: all go on
        ids, note, large, cursor = fanout(me, st["on"], ctx, s.op, left, ctx.get("next_after"))
        if note == "capped": loading.record(s.wid, item, {"op": "fanout-capped", "written_at_most": most}, cause)
        if note == "unread": loading.record(s.wid, item, {"op": "fanout-unread", "links_read": loading.LIMS["fanout_reads"] * 200}, cause)
        for nid in large: loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": "too large to read"}, cause)
        ctx["fanout_left"] = left - len(ids)
        done, why = 0, None
        for nid in ids:
            try:
                if st["action"] == "write_fact":
                    body = step_values.fill(st["body"], ctx)
                    runs_steps.act(me, [{"op": "fact", "node": nid, "body": body, "source": step_values.fact_source(st, ctx, aid)}], s.wrote(ctx, cause, aid, nid, ["fact", runs_chain.stable((ctx.get("_raw") or st).get("body"), body, ctx)]))
                else: s.set_field(me, nid, st, ctx, cause, aid)
                done += 1
            except loading.Loop: raise   # a loop stops the item loudly (run); it is never one skipped node
            except outcomes.Refused as e: why = outcomes.reason_word(str(e), "refused"); loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": why}, cause)
            except errors.Fail as f:
                if f.status >= 500: raise
                why = "the core refused the write (%d)" % f.status; loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "status": f.status}, cause)
        if ids and not done: raise outcomes.Refused(why or "every node refused")
        if cursor: s.go_on(st, ctx, aid, item, cause, i, cursor)   # after this item's own writes, never past a failed one
