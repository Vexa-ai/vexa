"""The grant step, and the account a step targets: what a person's Grant lets a run do, checked in the write's own transaction."""

import json

from core.api.connections import declared_accounts
from core.api.connections import grants
from core.api.language import check
from core.api.language import forms
from core.api.language import pipeline as language_steps
from core.api.language import when_written as language_triggers
from core.api.language import values
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.request import transaction
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs.step_kinds import step_values
from core.api.runs import step_kinds as runs_steps


class GrantSteps:
    """Grants and account targets, as run_as."""

    def mapped_person_ok(s, ctx, me):
        """A Person copied from a mapped fact counts only when a per_person mapping of the operator's, valid now, wrote it for run_as
        (me), with the broker's source on the fact"""
        f = ctx.get("fact") or {}
        m = records_nodes.node_or_none(s.op, f.get("mapping")) if isinstance(f.get("mapping"), str) and forms.UUID.fullmatch(f["mapping"]) else None
        return bool(f.get("kind") == "mapped" and ctx.get("fact_by") == str(me) and str(ctx.get("fact_source", "")).startswith("broker:")
                    and m and loading.by_operator(m) and not check.check_mapping(records_nodes.body_of(m)) and records_nodes.body_of(m).get("per_person") is True)

    def grant(s, st, ctx, ab, me, cause):
        """Gives `see` on one node to the account group of the Person that the broker's hook fact, or a mapped fact, names. The rules:
        run_as wrote the node's current revision and may change it. The node is a record, never a Collection or a Group, since `see` on one
        of those would show everything filed in it or held by it. A Person from a mapped fact counts only when a per_person mapping of
        run_as wrote it, under the broker's source. The group is the node at that Person's own key account-group:<person>, read as the
        operator, and must be a Group.

        A live see or change the group already holds without an end: done, nothing written. The node's checks run again in the write's own
        transaction with its row locked (grant_checks), so a revision by another writer between the read and the write refuses."""
        tr = ab.get("trigger") or {}
        hook = tr.get("on") == "fact" and tr.get("fact_kind") == "hook" and ctx.get("fact")
        mapped = tr.get("on") == "fact" and tr.get("fact_kind") == "mapped" and ctx.get("fact")
        if not (hook or mapped): raise outcomes.Refused("grant: only under the broker's hook fact or a mapped fact")
        if st.get("kind") != "see": raise outcomes.Refused("grant: see only")
        src = st.get("to", {}).get("account_group")
        if not (isinstance(src, dict) and set(src) == {"copy"} and str(src["copy"]).startswith("fact.")): raise outcomes.Refused("grant: the Person is copied from the hook fact only")
        if mapped and not hook and not (src == {"copy": language_steps.MAPPED_PERSON} and s.mapped_person_ok(ctx, me)):
            raise outcomes.Refused("grant: the Person is not one a per_person mapping of run_as wrote")
        nid = runs_steps.resolve(st["on"], ctx, s.op)
        ok, person = values.value(src, ctx)
        if not ok or not isinstance(person, str) or not forms.UUID.match(person): raise outcomes.Refused("grant: no Person to give sight to")
        n = records_nodes.node_or_none(me, nid)
        if not n: raise outcomes.Refused("grant: run_as may not see the target node")
        if not n.get("can_change"): raise outcomes.Refused("grant: run_as may not change the target node")
        if str(n.get("by")) != str(me): raise outcomes.Refused("grant: the target was last written by another than run_as")
        if records_nodes.body_of(n).get("kind") in GRANT_NOT: raise outcomes.Refused("grant: the target is a Collection or a Group")
        group = records_keys.key_id(person, declared_accounts.ACCOUNT_GROUP + person)
        g = records_nodes.node_or_none(s.op, group)
        if not g or records_nodes.body_of(g).get("kind") != "Group": raise outcomes.Refused("grant: no account group")
        if any(str(x.get("holder")) == group and x.get("kind") in ("see", "change") and not x.get("until") for x in n.get("grants") or []): return
        def pre(c):
            why = grant_checks(c, me, nid)
            if why: raise outcomes.Refused("grant: %s" % why)
        runs_steps.act(me, [{"op": "link", "src": group, "dst": nid, "kind": "see"}], cause, pre=pre)

    def check_grant(s, person, connection, call, me):
        gid = grants.grant_of(person, connection, me); g = records_nodes.node_or_none(s.op, gid, ["grant"])
        why = grants.grant_problem(g, (g or {}).get("facts", []), person, connection, me, s.broker(), call)
        if why: raise outcomes.Refused(why)
        return gid

    def account_in(s, t, ctx, me, ab=None):
        """create's `in` {account, of, grant} -> (the Collection's id, pre(c): the checks a to f in the write's own transaction,
        step_values.account_checks). The Person comes from a hop with `via` and `by`, read like any keyed target, or from a copy, where
        check.py allows one: of the broker's hook fact, or of a mapped fact that a per_person mapping of run_as wrote. On a schedule a
        copied `of` is only the slot's own Person (own_slot). The account group is at that Person's own key and the Collection at the
        literal key in the group's key space: no id is read from any field. A miss raises Refused, "account target: ...". ab: the
        automation's body; when absent, that of the automation the item names."""
        if ab is None: ab = records_nodes.body_of((getattr(s, "autos", None) or {}).get((ctx.get("item_body") or {}).get("automation")) or {"body": "{}"})
        tr = ab.get("trigger") if isinstance(ab.get("trigger"), dict) else {}
        try:
            if values.is_copy(t["of"]) and language_triggers.is_schedule(tr): s.own_slot(t, ctx, me, ab)
            if not values.is_copy(t["of"]): person = runs_steps.resolve(t["of"], ctx, s.op)
        except outcomes.Refused as e: raise outcomes.Refused("account target: %s" % e) from e
        if values.is_copy(t["of"]):
            if t["of"] == {"copy": language_steps.MAPPED_PERSON}:   # only a per_person row that run_as itself wrote
                if not s.mapped_person_ok(ctx, me):
                    raise outcomes.Refused("account target: the Person is not one a per_person mapping of run_as wrote")
            ok, person = values.value(t["of"], ctx); trusted = me
        else: ok, trusted = True, t["of"]["by"]
        if not ok or not isinstance(person, str) or not forms.UUID.match(person): raise outcomes.Refused("account target: no Person to file for")
        group = records_keys.key_id(person, declared_accounts.ACCOUNT_GROUP + person)
        coll = records_keys.space_key_id(group, t["account"])
        gid, broker = grants.grant_of(person, t["grant"], trusted), s.broker()
        def pre(c):
            why = step_values.account_checks(c, me, s.op, person, group, coll, gid, t["grant"], trusted, broker)
            if why: raise outcomes.Refused("account target: %s" % why)
        return coll, pre

    def own_slot(s, t, ctx, me, ab):
        """On a schedule, a copied `of` is only the own Person of a slot of for_each {kind: Person, grant: C} ({copy: node},
        language/pipeline.py own_person_slot), with `grant` C. That Person must be ctx.trigger.person, which run() sets only after grant_owner
        found them again with their Grant good, and the item's own node, still a live Person that run_as sees; and their Grant on C is good,
        read again here. Check f reads it once more in the write's own transaction. Raises Refused, which the caller words, else None."""
        fe, held = ab["trigger"].get("for_each") or {}, (ctx.get("trigger") or {}).get("person")
        inp = (ctx.get("item_body") or {}).get("input") or {}
        if not (language_steps.own_person_slot(ab) and t["of"] == {"copy": "node"} and t["grant"] == fe.get("grant") and inp.get("on") == "each"
                and isinstance(held, str) and held == ctx.get("node") == inp.get("node")):
            raise outcomes.Refused("a schedule files only in the slot's own Person's collection, under its for_each grant")
        n = records_nodes.node_or_none(me, held)
        if not n or n.get("ended") or records_nodes.body_of(n).get("kind") != "Person": raise outcomes.Refused("the slot's Person is not one run_as sees now")
        if not s.grant_good(held, fe["grant"], me): raise outcomes.Refused("f: the slot's Person has no good Grant on %s to run_as now" % fe["grant"])



GRANT_NOT = ("Collection", "Group")   # kinds a grant step never targets


def grant_checks(c, me, nid):
    """The grant step's checks of its target in the grant's own transaction: as run_as, with the row locked FOR UPDATE under
    core_may_change, its current revision by run_as, and not a Collection or a Group -> None, or why."""
    transaction.act_as(c, me)
    r = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_change(id) FOR UPDATE", (nid,)).fetchone()
    if not r: return "run_as may not change the target node"
    if str(r[1]) != str(me): return "the target was last written by another than run_as"
    try: b = json.loads(r[0]) if isinstance(r[0], str) else r[0]
    except (TypeError, ValueError): b = None
    if not isinstance(b, dict): return "the target has no body"
    if b.get("kind") in GRANT_NOT: return "the target is a Collection or a Group"
    return None
