"""Whom a run may reach: whether a record is in an automation's scope, or in an account's, and whose Grant lets a grant trigger act for a
person. Each is read as the automation's own identity (run_as); a read refused for now raises, as it does not say that a record is outside."""

import json
import time

from core.api.connections import broker as connections_broker
from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import declared_accounts
from core.api.language import forms
from core.api.records import find
from core.api.records import nodes as records_nodes
from core.api.records import search
from core.api.request import errors
from core.api.runs import loading
from core.api.runs import step_kinds as runs_steps


class Reach:
    def in_scope(s, me, nid, scope):
        """The node is `in` scope within scope_hops hops (Limits record), walked as run_as (me): only through nodes run_as may see.
        A walk refused for now raises, here and in the two checks below: it does not say that the node is outside."""
        try: w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(loading.LIMS["scope_hops"])], "lim": [str(loading.LIMS["scope_nodes"])],
                                   "ended": ["1"]})   # structure, ended or not
        except errors.Fail as f:
            errors.raise_busy(f)
            return False
        return scope in {r["id"] for r in w.get("results", [])}

    def in_account_scope(s, me, nid, key):
        """Scope {account: <key>}: nid is `in` (within scope_hops hops, walked as run_as, as in_scope) the node at <key> in some person's
        own account group's key space, and run_as holds that node through an account.right:<key>:<group> that the landed declarations name:
        a live see or change from that group on the node, where run_as is that group or a member of it. Each is read as run_as. The match is
        the id worked out from the person's group and the key, never an id read from a field. No account.new:<key> landed, or no
        account.right on it: nothing is in scope.

        The person is only a candidate: the collection's last writer. A collection last edited by anyone else does not match, and its
        records fire nothing until its person writes it again."""
        groups = s.account_rights(key)
        if not groups: return False
        lst, mine = str(loading.LIMS["list_nodes"]), None
        try: w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(loading.LIMS["scope_hops"])], "lim": [str(loading.LIMS["scope_nodes"])],
                                   "ended": ["1"]})
        except errors.Fail as f:
            errors.raise_busy(f)
            return False
        for r in w.get("results", []):
            c = records_nodes.node_or_none(me, r["id"]); p = c and c.get("by")
            if not p or not connections_broker.in_key_space(r["id"], connections_broker.account_group_of(str(p)), key): continue
            held = set()
            for k in ("see", "change"):   # the holders of a live right on this account's node that run_as sees
                try: held |= {x["id"] for x in search.walk(me, {"node": [r["id"]], "kind": [k], "dir": ["in"], "depth": ["1"], "lim": [lst]}).get("results", [])}
                except errors.Fail as f:
                    errors.raise_busy(f)
            if not held & groups: continue   # this account does not grant the declared right
            if mine is None: mine = runs_steps.own_groups(me)   # run_as and its groups (core_groups), not a walk from its own node
            if held & groups & mine: return True
        return False

    def account_rights(s, key):
        """The groups an account.right:<key>:<group> {kind: see|change} names, when account.new:<key> is landed too -> a set of ids, empty
        when there are none. The landed declarations are read again after each landing the listener names, and at least once a minute."""
        t = time.monotonic()
        if s.decl_at is None or t - s.decl_at >= 60.0:
            s.decl = calls.declared_now(); s.decl_at = t
        d = s.decl or {}
        if not isinstance(d.get("account.new:%s" % key), dict): return set()
        pre = "account.right:%s:" % key
        return {k[len(pre):] for k, v in d.items() if k.startswith(pre) and forms.UUID.match(k[len(pre):])
                and isinstance(v, dict) and v.get("kind") in ("see", "change")}

    def grant_owner(s, me, nid, n, connection):
        """For a grant trigger: the person whose records nid is -> their id, or None. run_as must see the node. The person is the node
        itself when it is a Person; else the one Person whose own collection the node is filed `in`: at a key new_account declares, in their
        own group's key space, last written by them. More than one such person: None. That person's Grant grant:<connection>:<run_as> must
        be good now (grant_problem). Who wrote the node itself is not checked. A read refused for now raises: it does not say that there is
        no such person."""
        if not n: return None
        try:
            if records_nodes.body_of(n).get("kind") == "Person": owners = {str(nid)}
            else:
                w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": ["1"], "lim": [str(loading.LIMS["list_nodes"])]})
                owners, keys = set(), None   # read as run_as: only through collections run_as may see
                for r in w.get("results", []):
                    c = records_nodes.node_or_none(me, r["id"]); p = c and c.get("by")
                    if not p: continue
                    g, keys = s.own_space(str(p), keys)
                    if any(connections_broker.in_key_space(r["id"], g, k) for k in keys): owners.add(str(p))
            if len(owners) != 1: return None
            p = owners.pop()
            return p if s.grant_good(p, connection, me) else None
        except errors.Fail as f:
            errors.raise_busy(f)
            return None

    def own_space(s, p, keys=None):
        """Person p's own group and the keys declared in its key space (keys: already read)."""
        return connections_broker.account_group_of(p), keys if keys is not None else [e["key"] for e in declared_accounts.entries(now=True)]

    def grant_good(s, p, connection, me):
        """p's Grant grant:<connection>:<run_as>, read as the operator, is good now (grant_problem). One check for the grant trigger and
        for_each.grant."""
        g = records_nodes.node_or_none(s.op, grants.grant_of(p, connection, me), ["grant"])
        return not grants.grant_problem(g, (g or {}).get("facts", []), p, connection, me, s.broker())

    def grant_persons(s, me, connection, cursor=None):
        """For for_each.grant: one read of the Grants of that connection and automation that the operator sees (find: live nodes only) ->
        (their writers, the next cursor or None). They are candidates only: each is checked with grant_good when visited."""
        where = {"all": [{"path": "record.connection", "op": "eq", "value": connection}, {"path": "record.automation", "op": "eq", "value": me}]}
        q = {"kind": ["Grant"], "where": [json.dumps(where, separators=(",", ":"))], "lim": [str(loading.LIMS["list_nodes"])], "fields": ["kind"]}
        if cursor: q["cursor"] = [cursor]
        f = find.find(s.op, q)
        out = []
        for r in f.get("results", []):
            p = str(r.get("by") or "")
            if forms.UUID.match(p) and p not in out: out.append(p)
        return out, f.get("cursor")

