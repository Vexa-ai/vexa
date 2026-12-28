"""Can this automation run? Every refusal says which part is wrong and why."""

import re

from core.api.language import automation_limits
from core.api.language import clock as language_clock
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping
from core.api.language import ops as core
from core.api.language import shape
from core.api.language import reduce
from core.api.language import repeats
from core.api.language import pipeline
from core.api.language import when_written
from core.api.language import values
from core.api.language import when

SEALED_STEPS = ("snapshot", "put_copies")                       # an automation with one of these is sealed
SEALED_ONLY = SEALED_STEPS + ("verify",)                        # and has only these
RESERVED = ("kind", "source", "request_id", "mapping", "skipped")
WRITES = ("facts", "fields")  # what a mapping writes: a mapped fact per item (default), or the node's own fields
# Policy limits are not here: every count and horizon comes from the operator's Limits record (limits/limits.py; within() checks an
# automation against it, effective() applies its `needs`). This file checks only shapes.

# write_fact.source: a fact step may set the written fact's source by copying ONE field of the trigger record itself
# ({copy: "record.<field>"} or {copy: "fact.<field>"}; not a literal, a template or a deeper path). At run time the copied value must be a
# string that starts with one of these fixed prefixes, then 3..200 characters of SOURCE_TAIL, the whole value matched (fullmatch);
# anything else refuses the step and nothing is written. Every other fact an automation writes keeps automation:<id>. The prefixes are
# generic provenance markers (a reviewer's verdict, an image's record), not the prefixes the worker itself trusts (the hook writer's,
# runs/step_kinds/run.py from_hook; a report's own automation: fact).
SOURCE_PREFIXES = ("review:", "build:")
SOURCE_FROM = re.compile(r"^(record|fact)\.[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
SOURCE_TAIL = re.compile(r"[A-Za-z0-9._/:#-]{3,200}")


def _copy(x, what):
    if x == {"copy": "node"}: return  # the trigger node's own id (a create's body may point at it)
    if values.is_as(x):                                  # a copied value converted by one fixed converter (CONVERT)
        forms._s(x["copy"], forms.PATH, what + " path")
        if x["as"] != "link":
            if set(x) != {"copy", "as"}: raise forms.Bad("%s: %s is copy and as only" % (what, x["as"]))
            return
        h = x.get("hosts")  # link: the first https link on one of hosts (or under one), in order
        if not isinstance(h, list) or not 1 <= len(h) <= 8 or len(set(h)) != len(h): raise forms.Bad("%s: link's hosts are 1 to 8 names" % what)
        for n in h: forms._s(n, convert.LINK_HOST, what + " host")
        if "path_prefix" in x: forms._s(x["path_prefix"], convert.LINK_PATH, what + " path_prefix")
        return
    forms._keys(x, ("copy",), ("copy",), what); forms._s(x["copy"], forms.PATH, what + " path")


def _value(x, what):
    if language_clock.is_period(x): raise forms.Bad("%s: {period: true} is a create's key only, under an every() trigger" % what)
    if shape.is_op(x):  # an op tree: {op, args}, the fixed op set of language; its args are values
        core.check(x, what, _value, forms.PATH)
        return
    if language_clock.is_now(x):  # the time the worker runs the step: {now: "time"}, RFC 3339 UTC to the second
        language_clock.check_now(x, what)
        return
    # a fresh uuid, fixed by the work item (bind_new): {new: "uuid"}, or {new: "uuid", name}: one id shared by name across the item's steps
    if values.is_new(x):
        forms._keys(x, ("new",), ("new", "name"), what)
        if x["new"] != "uuid": raise forms.Bad("%s: new is uuid" % what)
        if "name" in x: forms._s(x["name"], forms.FIELD, what + " name")
        return
    if values.is_multiplied(x):  # copied whole numbers multiplied together, times 10^k, floor-divided by a whole number
        forms._s(x["copy"], forms.PATH, what + " path")
        by = x.get("by", [])
        if not isinstance(by, list) or len(by) > 3: raise forms.Bad("%s: by is a list of at most 3 paths" % what)
        for b in by: forms._s(b, forms.PATH, what + " by path")
        if "times" in x and (not forms.is_int(x["times"]) or x["times"] not in values.TIMES): raise forms.Bad("%s: times is 10, 100, ... or 10^9" % what)
        if "per" in x and not (forms.is_int(x["per"]) and 1 <= x["per"] <= 10 ** 6): raise forms.Bad("%s: per is a whole number from 1 to 10^6" % what)
        return
    if values.is_times(x):             # a whole number copied and multiplied by a literal power of ten (x100, x1000, ...): exact
        forms._s(x["copy"], forms.PATH, what + " path")
        if not forms.is_int(x["times"]) or x["times"] not in values.TIMES: raise forms.Bad("%s: times is 10, 100, ... or 10^9" % what)
        return
    if values.is_copy(x): _copy(x, what)


def _fields(d, what):
    if not isinstance(d, dict) or len(d) > 32: raise forms.Bad("%s is an object of at most 32 fields" % what)
    for k, v in d.items(): forms._s(k, forms.FIELD, what + " field"); _value(v, what + "." + k)


def _account(x, what):
    """create's `in` may be {account, of, grant}: the Collection at <account> in the key space of the account group of the Person `of`
    names, worked out and checked by the worker (runs/step_kinds/grant.py account_in). `of` is a keyed target with via and by, or a copy (only under
    a hook fact trigger, a mapped one copying fact.fields.person, or a for_each.grant schedule over Persons copying the slot's own
    Person: aut_origin, pipeline.own_person_slot)"""
    forms._keys(x, ("account", "of", "grant"), ("account", "of", "grant"), what)
    forms._s(x["account"], pipeline.ACCOUNT_KEY, what + " account")
    forms._s(x["grant"], forms.NAME, what + " grant")
    if values.is_copy(x["of"]): return _copy(x["of"], what + " of")
    if not (values.is_keyed(x["of"]) and "via" in x["of"] and "by" in x["of"]): raise forms.Bad("%s: of is a keyed target with via and by, or a copy" % what)
    _target(x["of"], what + " of")


def _target(x, what):
    if x == "record": return
    if values.is_copy(x): return _copy(x, what)
    if values.is_keyed(x):  # a node found by its key in one identity's key space: core_key_id(space, prefix:key); read only
        _value(x["key"], what + " key"); forms._s(x["prefix"], forms.FIELD, what + " prefix")
        if "via" in x: forms._s(x["via"], forms.FIELD, what + " via")   # the node id that node carries in this field (one hop, e.g. an outside id to its record)
        if "by" in x: forms._s(x["by"], forms.UUID, what + " by")  # the hop counts only that node's revision by this identity
        if values.is_keyed(x["space"]) or not (x["space"] == "record" or values.is_copy(x["space"]) or isinstance(x["space"], str)): raise forms.Bad("%s space is a node" % what)
        return _target(x["space"], what + " space")
    if isinstance(x, str) and (forms.SEED.match(x) or forms.UUID.match(x)): return
    raise forms.Bad("%s is record, a copy, a @seed: key or a node id" % what)


def _each_linked(x, what):
    forms._keys(x, ("each_linked",), ("each_linked",), what); e = x["each_linked"]; w = what + " each_linked"
    forms._keys(e, ("to", "link", "direction", "kind"), ("to", "link", "direction", "kind", "where", "items"), w)
    _target(e["to"], w + " to")
    if not forms.is_int(e["link"]) or not 100 <= e["link"] <= 32767: raise forms.Bad("%s: only link kinds 100 and up" % w)
    if e["direction"] not in ("out", "in"): raise forms.Bad("%s: direction is out or in" % w)
    forms._s(e["kind"], forms.KIND, w + " kind")
    if "where" in e:
        if not isinstance(e["where"], dict) or not 1 <= len(e["where"]) <= 8: raise forms.Bad("%s: where is an object of 1 to 8 fields" % w)
        for k, v in e["where"].items():
            forms._s(k, forms.FIELD, w + " where field")
            if values.is_copy(v): raise forms.Bad("%s: a where value is a literal" % w)
    if "items" in e and (not forms.is_int(e["items"]) or e["items"] < 1):  # 1 is the one item a step has without it;
        raise forms.Bad("%s: items is a whole number, at least 1" % w)            # its top is the Limits record's fanout_items (within)


def _targets(x, what):
    """write_fact.on and set_field.on: one target, or each node linked to one (each_linked)"""
    if isinstance(x, dict) and "each_linked" in x: return _each_linked(x, what)
    _target(x, what)


def _leaf(x, what, ops=forms.OPS):
    forms._keys(x, ("path", "op"), ("path", "op", "value"), what)
    forms._s(x["path"], forms.PATH, what + " path")
    if x["op"] not in ops: raise forms.Bad("%s: unknown comparison %r" % (what, x["op"]))
    if x["op"] in forms.NOVALUE:
        if "value" in x: raise forms.Bad("%s: %s takes no value" % (what, x["op"]))
    elif "value" not in x: raise forms.Bad("%s: %s needs a value" % (what, x["op"]))
    elif values.is_copy(x["value"]): raise forms.Bad("%s: a comparison's value is a literal" % what)
    elif x["op"] in forms.WITHIN and not (forms.is_int(x["value"]) and 1 <= x["value"] <= 31622400):
        raise forms.Bad("%s: %s is whole seconds, 1 to 31622400" % (what, x["op"]))




# the check of each action's words, looked up when called: steps and reduce import this module back
ACTIONS = {"write_fact": lambda x, what: pipeline.write_fact(x, what), "require": lambda x, what: pipeline.require(x, what), "set_field": lambda x, what: pipeline.set_field(x, what), "create": lambda x, what: pipeline.create(x, what),
           "link": lambda x, what: pipeline.link(x, what), "unlink": lambda x, what: pipeline.link(x, what), "end": lambda x, what: pipeline.end(x, what), "unend": lambda x, what: pipeline.end(x, what), "grant": lambda x, what: pipeline.give(x, what), "tally": lambda x, what: pipeline.tally(x, what),
           "request": lambda x, what: pipeline.request(x, what), "agent": lambda x, what: pipeline.agent(x, what), "map": lambda x, what: pipeline.hook(x, what), "fetch_url": lambda x, what: pipeline.fetch(x, what),
           "keep_file_from": lambda x, what: pipeline.keep_file_from(x, what), "snapshot": lambda x, what: pipeline.snapshot(x, what), "put_copies": lambda x, what: pipeline.put_copies(x, what),
           "verify": lambda x, what: pipeline.put_copies(x, what), "reduce": lambda x, what: reduce.check(x, what)}


def _step(x, what):
    if not isinstance(x, dict): raise forms.Bad("%s is an object" % what)
    if "each" in x or "save_as" in x: repeats.check_words(x, what); x = repeats.plain(x)
    a = x.get("action")
    if a == "require" and "fact" in x: pipeline.require_fact(x, what)
    elif isinstance(a, str) and a in ACTIONS: ACTIONS[a](x, what)
    else: raise forms.Bad("%s: no such action %r" % (what, a))


def _https_loc(v, what):
    """an https location: a literal, or copied (checked again, with the guard, when the step runs)"""
    if values.is_copy(v): _copy(v, what); return
    if not isinstance(v, str) or not v.startswith("https://") or len(v) > 2000 or any(c.isspace() for c in v): raise forms.Bad("%s: an https location of at most 2000, or a copy" % what)


def _list(x, what):
    """a list held in one field of one node: {of: target, field}"""
    forms._keys(x, ("of", "field"), ("of", "field"), what); _target(x["of"], what + " of"); forms._s(x["field"], forms.FIELD, what + " field")


GUARDED = ("write_fact", "set_field", "link", "end", "unend")   # the steps an on_fail {when, step} may carry: none a check above reads


def is_sealed(b):
    """the automation has a snapshot or put_copies step: then every step it has (steps and on_fail) is snapshot, put_copies or
    verify (the contract), and it runs as a self-held identity (runs/step_kinds/sealed.py sealed)"""
    return any(isinstance(st, dict) and st.get("action") in SEALED_STEPS for k in ("steps", "on_fail") for st in (b.get(k) or []))


def _trigger(t):
    if not isinstance(t, dict): raise forms.Bad("trigger is an object")
    if when_written.is_schedule(t): return trigger_schedule(t)
    on = t.get("on")
    allowed = {"create": ("on", "kind"), "change": ("on", "kind", "field"), "fact": ("on", "kind", "fact_kind"),
               "end": ("on", "kind"), "unlink": ("on", "kind", "link")}.get(on)
    if not allowed: raise forms.Bad("trigger on is create, change, fact, end or unlink, or the trigger is a schedule ({every} or {daily, zone})")
    allowed = allowed + ("grant",)  # also on the records of a person whose Grant on this connection names run_as
    if "grant" in t:
        forms._s(t["grant"], forms.NAME, "trigger grant (a connection name)")
        if on == "fact" and t.get("fact_kind") == "hook": raise forms.Bad("a hook trigger has no grant: the hook names its own person")
    if "link" in t and (not forms.is_int(t["link"]) or not 1 <= t["link"] <= 32767): raise forms.Bad("trigger link is a link kind number")
    forms._keys(t, ("on", "kind") + (("fact_kind",) if on == "fact" else ()), allowed, "trigger")
    forms._s(t["kind"], forms.KIND, "trigger kind")
    if "field" in t: forms._s(t["field"], forms.FIELD, "trigger field")
    if "fact_kind" in t: forms._s(t["fact_kind"], forms.FIELD, "trigger fact_kind")


def _for_each(f):
    """{kind, when?, due?, space?, grant?}: each slot, the steps run once per node of `kind` in the automation's scope that run_as may
    see, whose record meets `when` (the same grammar as the automation's own when, over ctx.record), and, with `due` {field, lead}, whose
    record.field (a time) is at most `lead` seconds away (or already past). The run's ctx.node is that node, so steps copy from record.*
    as on a create or change trigger.
    With `space`: per node of `kind` that Group has change on instead, which includes every node keyed in its key space; run_as must be a
    member of that Group.
    With `grant` (a connection name, not with `space`): per node of `kind` among the records of each person whose live Grant on that
    connection names run_as, found as a grant trigger finds them (runs/reach.py grant_owner: the Person node itself, or a node `in`
    one of their own collections), so a schedule and a grant trigger reach the same records on the same consent."""
    if not isinstance(f, dict): raise forms.Bad("for_each is an object")
    forms._keys(f, ("kind",), ("kind", "when", "due", "space", "grant"), "for_each")
    if "space" in f and "grant" in f: raise forms.Bad("for_each names a space or a grant, not both")
    if "grant" in f: forms._s(f["grant"], forms.NAME, "for_each grant (a connection name)")
    if "space" in f and not (isinstance(f["space"], str) and (forms.UUID.match(f["space"]) or forms.SEED.match(f["space"]))): raise forms.Bad("for_each space is a Group's node id or a @seed: key")
    forms._s(f["kind"], forms.KIND, "for_each kind")
    if "when" in f: when._when(f["when"], 0, "for_each when")
    if "due" in f:
        d = f["due"]
        if not isinstance(d, dict): raise forms.Bad("for_each due is an object")
        forms._keys(d, ("field", "lead"), ("field", "lead"), "for_each due")
        forms._s(d["field"], forms.FIELD, "for_each due field")
        ld = d["lead"]
        if isinstance(ld, dict):  # the lead read from a field of a node (the record, or one it names), else default
            forms._keys(ld, ("on", "field", "default"), ("on", "field", "default"), "for_each due lead")
            _target(ld["on"], "for_each due lead on"); forms._s(ld["field"], forms.FIELD, "for_each due lead field")
            if not forms.is_int(ld["default"]) or ld["default"] < 0: raise forms.Bad("for_each due lead default is a whole number of seconds, at least 0 (its top: the Limits record)")
        elif not forms.is_int(ld) or ld < 0:
            raise forms.Bad("for_each due lead is a whole number of seconds, at least 0 (its top: the Limits record), or {on, field, default}")


def lead_default(d):
    """a due's lead when nothing is read: the literal lead, or {on, field, default}'s default"""
    return d["lead"]["default"] if isinstance(d["lead"], dict) else d["lead"]


def lead_read(d, v, top):
    """a {on, field, default} lead from the value v read in that field: a whole number of seconds >= 0, at most top; else default"""
    w = values.whole(v)
    return lead_default(d) if w is None or w < 0 else min(w, top)


def due(f, record, clock=None, lead=None):
    """for_each's due over one record: no due is true; a due field that is not a time does not. lead: the seconds the worker read
    for a {on, field, default} lead (lead_read); none: the literal lead or the default"""
    d = f.get("due")
    if not d: return True
    t = language_clock.epoch(record.get(d["field"]))
    return t is not None and t - (lead_default(d) if lead is None else lead) <= (clock or language_clock.now)()


def _run(x):
    forms._keys(x, ("kind", "state", "at", "rev"), ("kind", "state", "reason", "step", "at", "item", "items", "rev", "started", "ended", "ok", "writes", "wrote", "error", "retry"), "run")
    if x["kind"] != "run" or x["state"] not in ("done", "refused", "failed"): raise forms.Bad("run kind/state")
    if x["state"] != "done" and not isinstance(x.get("reason"), str): raise forms.Bad("a refused or failed run carries its reason")
    run_items(x)
    forms._s(x["at"], forms.TIME, "at")
    if "item" in x: forms._s(x["item"], forms.UUID, "item")
    if not forms.is_int(x["rev"]) or x["rev"] < 1: raise forms.Bad("rev")
    for k in ("started", "ended"):
        if k in x: forms._s(x[k], forms.TIME, k)
    run_tail(x)


def _cause(x):
    forms._keys(x, ("automation", "rev", "item", "depth"), ("automation", "rev", "item", "event", "depth", "chain"), "cause")
    forms._s(x["automation"], forms.UUID, "automation"); forms._s(x["item"], forms.UUID, "item")
    if not forms.is_int(x["depth"]) or x["depth"] < 1: raise forms.Bad("cause depth is a whole number, at least 1 (no top: a chain stops on a loop or on its starter's cap a minute)")
    if "chain" in x: _chain(x["chain"])


CHAIN_ID = re.compile(r"^[A-Za-z0-9:/_.-]{1,200}$")
FP = re.compile(r"^[0-9a-f]{16}$")


def _chain(c):
    """cause.chain {id, by, seen}: the chain a write belongs to (id: the outside event that started it; by: whose cap a minute it counts on)
    and the fingerprints of the writes made in it so far (runs/chain.py fingerprint), so the same automation writing the same value on the same
    node again in one chain is seen as a loop"""
    forms._keys(c, ("id", "by", "seen"), ("id", "by", "seen"), "chain")
    forms._s(c["id"], CHAIN_ID, "chain id"); forms._s(c["by"], forms.UUID, "chain by")
    if not isinstance(c["seen"], list) or not all(isinstance(f, str) and FP.match(f) for f in c["seen"]): raise forms.Bad("chain seen is a list of fingerprints")


def _answer_fact(x):
    forms._keys(x, ("kind", "request_id", "connection", "call", "status"), ("kind", "request_id", "connection", "call", "status", "reason", "written", "skipped_older"), "answer")
    if x["kind"] != "answer" or x["status"] not in ("ok", "refused", "failed"): raise forms.Bad("answer kind/status")


def copies(x, root):
    """x carries a {copy: path} whose path starts at root"""
    if isinstance(x, dict):
        if values.is_copy(x) and isinstance(x["copy"], str) and x["copy"].split(".")[0] == root: return True
        if values.is_multiplied(x) and isinstance(x.get("by"), list) and any(isinstance(b, str) and b.split(".")[0] == root for b in x["by"]): return True
        if shape.is_op(x) and any(p.split(".")[0] in (root, "?") for p in core.paths(x)): return True   # a get is a copy
        return any(copies(v, root) for v in x.values())
    return isinstance(x, list) and any(copies(v, root) for v in x)


def _automation(b):
    """each rule reads one trigger, so an automation with a list of them is judged once for each"""
    if not isinstance(b.get("trigger"), list): return _automation_one(b)
    when_written.check_list(b["trigger"])
    for one in when_written.views(b): _automation_one(one)


def _automation_one(b):
    forms._keys(b, ("kind", "name", "run_as", "scope", "trigger", "steps"), ("kind", "name", "run_as", "scope", "trigger", "when", "steps", "on_fail", "needs"), "automation")
    if b["kind"] != "Automation": raise forms.Bad("kind is Automation")
    if not isinstance(b["name"], str) or not 1 <= len(b["name"]) <= 120: raise forms.Bad("name is 1 to 120 characters")
    forms._s(b["run_as"], forms.UUID, "run_as")
    aut_scope(b)
    _trigger(b["trigger"])
    if "when" in b: when._when(b["when"], 1, "when")
    for k in ("steps", "on_fail"):
        if k in b: aut_steps(b, k)
    if "needs" in b: aut_needs(b["needs"])
    repeats.check_reads(b)
    aut_period(b)
    for k in ("steps", "on_fail"):  # each_linked.items: a step that goes on runs alone, from its cursor
        for st, el in automation_limits.fanned(b, k):
            if el.get("items", 1) != 1: aut_items(b, k, st)
    if is_sealed(b) and not all(st.get("action") in SEALED_ONLY for k in ("steps", "on_fail") for st in (b.get(k) or [])):
        raise forms.Bad("an automation with a snapshot or put_copies step has only snapshot, put_copies and verify steps (a sealed automation does nothing else)")
    aut_origin(b)


def _mapping(m):
    forms._keys(m, ("kind", "key", "node", "fields"), ("kind", "name", "each", "key", "cursor", "node", "fields", "as", "max_items", "next", "per_person", "carry", "links", "write", "rules", "nodes"), "mapping")
    if "per_person" in m and m["per_person"] is not True: raise forms.Bad("per_person is true or absent")
    if m.get("per_person") and ({"person", "on"} & set(m["fields"])): raise forms.Bad("a per_person mapping's fields person and on are the worker's own")
    if "carry" in m: mapping.mp_carry(m)
    if m["kind"] != "Mapping": raise forms.Bad("kind is Mapping")
    if "each" in m: forms._s(m["each"], forms.MEACH, "each")
    forms._s(m["key"], forms.MPATH, "key")
    if "cursor" in m: forms._s(m["cursor"], forms.MPATH, "cursor")
    n = m["node"]; mapping.mp_node(n)
    f = m["fields"]; mapping.mp_fields(f)
    if "write" in m and m["write"] not in WRITES: raise forms.Bad("write is facts or fields")
    if "rules" in m: mapping.mp_guards(m, f, n)
    mapping.mp_as(m)
    if "max_items" in m and not (forms.is_int(m["max_items"]) and m["max_items"] >= 1): raise forms.Bad("max_items is a whole number, at least 1 (its top: the Limits record)")
    if "next" in m: mapping.mp_next(m)
    if "nodes" in m: mapping.mp_nodes(m)


def _links(x):
    """the links a mapping knows, in its own data: {host, path, word, sub?}. A link is a https link whose host is host (or, with sub, any
    host under it) and whose path starts with path; word names it. No pattern language: a host, a path prefix, a word."""
    if not isinstance(x, list) or not 1 <= len(x) <= 32: raise forms.Bad("links is 1 to 32 entries")
    for e in x:
        forms._keys(e, ("host", "path", "word"), ("host", "path", "word", "sub"), "links entry")
        if not (isinstance(e["host"], str) and convert.LINK_HOST.fullmatch(e["host"])): raise forms.Bad("links host is a lower-case host name")
        if not (isinstance(e["path"], str) and convert.LINK_PATH.fullmatch(e["path"])): raise forms.Bad("links path starts with / (at most 100)")
        forms._s(e["word"], forms.FIELD, "links word")
        if "sub" in e and not isinstance(e["sub"], bool): raise forms.Bad("links sub is true or false")


def _mapped(x):
    forms._keys(x, ("kind", "mapping", "request_id", "fields"), ("kind", "mapping", "request_id", "fields", "skipped"), "mapped")
    for v in x["fields"].values():
        if not isinstance(v, (str, int, float, bool)): raise forms.Bad("mapped values are scalars")


def _cursor_fact(x):
    forms._keys(x, ("kind", "mapping", "request_id", "value"), ("kind", "mapping", "request_id", "value", "item", "node"), "cursor")
    if "item" in x and not (isinstance(x["item"], str) and forms.UUID.match(x["item"])): raise forms.Bad("cursor item is a work item's id")
    if "node" in x and not (isinstance(x["node"], str) and forms.UUID.match(x["node"])): raise forms.Bad("cursor node is the for_each node's id (next.resume)")
    if x["kind"] != ("cursor:%s:%s" % (x.get("node"), x.get("mapping")) if "node" in x else "cursor"):
        raise forms.Bad("cursor kind is cursor, or cursor:<node>:<mapping> with node (next.resume)")


def _bargs(a):
    if not isinstance(a, dict) or len(a) > 32: raise forms.Bad("args")
    for k, v in a.items():
        forms._s(k, forms.ARG, "argument")
        forms.no_cookie(k)
        sc = lambda y: y is None or isinstance(y, (str, int, float, bool))
        if not (sc(v) or (isinstance(v, list) and len(v) <= 64 and all(sc(y) for y in v))): raise forms.Bad("argument %s is a scalar or a list of scalars" % k)


def _request(r):
    forms._keys(r, ("v", "request_id", "connection", "call", "args", "as", "sent_at"),
          ("v", "request_id", "connection", "call", "args", "as", "grant", "run_as", "cause", "relay", "sent_at"), "request")
    if r["v"] != 1: raise forms.Bad("v is 1")
    forms._s(r["request_id"], forms.UUID, "request_id"); forms._s(r["connection"], forms.NAME, "connection"); forms._s(r["call"], forms.NAME, "call")
    if forms.NOSEND.search(r["call"]): raise forms.Bad("no call named send")
    _bargs(r["args"])
    if r["as"] is not None:
        forms._s(r["as"], forms.UUID, "as")
        if "grant" not in r: raise forms.Bad("a request for a person carries its grant")
    if "grant" in r: forms._s(r["grant"], forms.UUID, "grant")
    if ("run_as" in r) != ("cause" in r): raise forms.Bad("run_as and cause come together")
    if "run_as" in r: forms._s(r["run_as"], forms.UUID, "run_as"); _cause(r["cause"])
    elif r["as"] is None: raise forms.Bad("a request with no automation is the connections door's, for a person")
    if "relay" in r and (r["relay"] is not True or "run_as" in r or r["as"] is None): raise forms.Bad("relay is true, for a person, never with run_as")
    forms._s(r["sent_at"], forms.TIME, "sent_at")


def _stream(s):
    """broker.v1 stream: a closed object; v 1; stream_id, as and grant are uuids; connection and call are names;
    args as a request's; after, when present, a whole number >= 0; sent_at a time"""
    forms._keys(s, ("v", "stream_id", "connection", "call", "args", "as", "grant", "sent_at"),
          ("v", "stream_id", "connection", "call", "args", "as", "grant", "after", "sent_at"), "stream")
    if s["v"] != 1: raise forms.Bad("v is 1")
    forms._s(s["stream_id"], forms.UUID, "stream_id"); forms._s(s["connection"], forms.NAME, "connection"); forms._s(s["call"], forms.NAME, "call")
    if forms.NOSEND.search(s["call"]): raise forms.Bad("no call named send")
    _bargs(s["args"]); forms._s(s["as"], forms.UUID, "as"); forms._s(s["grant"], forms.UUID, "grant")
    if "after" in s and not (forms.is_int(s["after"]) and s["after"] >= 0): raise forms.Bad("after is a whole number >= 0")
    forms._s(s["sent_at"], forms.TIME, "sent_at")


def _bytes(s):
    """a bytes call: a closed object; v 1; bytes_id, as and grant are uuids; connection and call are names; args as a request's;
    range, when present, one byte range; sent_at a time"""
    forms._keys(s, ("v", "bytes_id", "connection", "call", "args", "as", "grant", "sent_at"),
          ("v", "bytes_id", "connection", "call", "args", "as", "grant", "range", "sent_at"), "bytes")
    if s["v"] != 1: raise forms.Bad("v is 1")
    forms._s(s["bytes_id"], forms.UUID, "bytes_id"); forms._s(s["connection"], forms.NAME, "connection"); forms._s(s["call"], forms.NAME, "call")
    if forms.NOSEND.search(s["call"]): raise forms.Bad("no call named send")
    _bargs(s["args"]); forms._s(s["as"], forms.UUID, "as"); forms._s(s["grant"], forms.UUID, "grant")
    if "range" in s: forms._s(s["range"], BYTE_RANGE, "range")
    forms._s(s["sent_at"], forms.TIME, "sent_at")


BYTE_RANGE = re.compile(r"^bytes=[0-9]{1,12}-([0-9]{1,12})?$")


def _answer(a):
    forms._keys(a, ("v", "request_id", "status"), ("v", "request_id", "status", "answer", "reason", "retry_after"), "answer")
    if a["v"] != 1: raise forms.Bad("v is 1")
    forms._s(a["request_id"], forms.UUID, "request_id")
    if a["status"] == "ok":
        if "answer" not in a or "reason" in a: raise forms.Bad("ok carries the answer and no reason")
    elif a["status"] in ("refused", "failed"):
        if "reason" not in a or "answer" in a: raise forms.Bad("%s carries a reason and no answer" % a["status"])
    else: raise forms.Bad("status is ok, refused or failed")
    if "retry_after" in a and not (forms.is_int(a["retry_after"]) and 1 <= a["retry_after"] <= 3600): raise forms.Bad("retry_after")


def _grant(g):
    forms._keys(g, ("kind", "connection", "person", "automation", "expires"), ("kind", "connection", "person", "automation", "expires", "calls"), "grant")
    if g["kind"] != "Grant": raise forms.Bad("kind is Grant")
    forms._s(g["connection"], forms.NAME, "connection"); forms._s(g["person"], forms.UUID, "person"); forms._s(g["automation"], forms.UUID, "automation")
    forms._s(g["expires"], forms.TIME, "expires")
    if "calls" in g:
        if not isinstance(g["calls"], list) or not 1 <= len(g["calls"]) <= 32 or len(set(map(str, g["calls"]))) != len(g["calls"]): raise forms.Bad("calls holds 1 to 32 distinct calls")
        for c in g["calls"]:
            forms._s(c, forms.NAME, "call")
            if forms.NOSEND.search(c): raise forms.Bad("no call named send")


def _grant_state(g):
    forms._keys(g, ("kind", "state", "at"), ("kind", "state", "at", "reason"), "grant_state")
    if g["kind"] != "grant" or g["state"] not in ("active", "expired", "revoked"): raise forms.Bad("grant state")


def _event(e):
    forms._keys(e, ("kind", "connection", "event_id", "body"), ("kind", "connection", "event_id", "body"), "event")
    if e["kind"] != "hook" or not isinstance(e["body"], dict): raise forms.Bad("event")


CHECKS = {"automation.schema.json#": _automation, "automation.schema.json#/$defs/run": _run, "automation.schema.json#/$defs/cause": _cause,
          "automation.schema.json#/$defs/answer": _answer_fact, "mapping.schema.json#": _mapping, "mapping.schema.json#/$defs/mapped": _mapped,
          "mapping.schema.json#/$defs/cursor_fact": _cursor_fact, "broker.schema.json#/$defs/request": _request,
          "broker.schema.json#/$defs/answer": _answer, "broker.schema.json#/$defs/event": _event, "broker.schema.json#/$defs/grant": _grant,
          "broker.schema.json#/$defs/grant_state": _grant_state, "broker.schema.json#/$defs/stream": _stream,
          "broker.schema.json#/$defs/bytes": _bytes}
# broker.v1 connection declarations live in the broker and are never read by the core


def check(ref, x):
    """None when x fits the contract item ref (a golden's `schema`), else why"""
    try: CHECKS[ref](x); return None
    except forms.Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e


def check_automation(b): return check("automation.schema.json#", b)


def check_chain(c):
    """None when c is a cause's chain {id, by, seen}, else why"""
    try: _chain(c); return None
    except forms.Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e
def check_mapping(m): return check("mapping.schema.json#", m)
def check_request(r): return check("broker.schema.json#/$defs/request", r)
def check_answer(a): return check("broker.schema.json#/$defs/answer", a)


def trigger_schedule(t):
    if "daily" in t: when_written.check_daily(t)
    else:
        forms._keys(t, ("every",), ("every", "for_each", "retry"), "trigger")
        if not forms.is_int(t["every"]) or t["every"] < 1: raise forms.Bad("every is a whole number of seconds (its bounds: the Limits record)")
    if "retry" in t and (not forms.is_int(t["retry"]) or t["retry"] < 60): raise forms.Bad("retry is a whole number of seconds, at least 60")
    if "retry" in t and "for_each" in t: raise forms.Bad("retry is for a schedule without for_each")
    if "for_each" in t: _for_each(t["for_each"])


def run_items(x):
    if "items" in x and (x["items"] != 0 or not forms.is_int(x["items"]) or x["state"] != "done" or "item" in x or x.get("wrote", 0) != 0):
        raise forms.Bad("items is 0, on a done run of a schedule slot that found no node: no item, wrote 0")
    if "item" not in x and "items" not in x: raise forms.Bad("run needs item")


def run_tail(x):
    if "ok" in x and not isinstance(x["ok"], bool): raise forms.Bad("ok is true or false")
    if "writes" in x and (not forms.is_int(x["writes"]) or x["writes"] < 0): raise forms.Bad("writes is a whole number")
    if "wrote" in x and (not forms.is_int(x["wrote"]) or x["wrote"] < 0): raise forms.Bad("wrote is a whole number")
    if "wrote" in x and x["state"] != "done" and x["wrote"] != 0: raise forms.Bad("a refused or failed run wrote 0")
    if "error" in x and (not isinstance(x["error"], str) or len(x["error"]) > 500): raise forms.Bad("error is text of at most 500")
    if "retry" in x and x["retry"] is not True: raise forms.Bad("retry is true")


def aut_scope(b):
    if pipeline.is_account_scope(b["scope"]):  # the collection at <key> in any person's own account group's key space
        forms._s(b["scope"]["account"], forms.FIELD, "scope account")
        if not (isinstance(b["trigger"], dict) and "on" in b["trigger"] and "grant" not in b["trigger"]):
            raise forms.Bad("an account scope is for an event trigger (on), not a schedule or a grant trigger")
    elif not (isinstance(b["scope"], str) and (forms.UUID.match(b["scope"]) or forms.SEED.match(b["scope"]))):
        raise forms.Bad("scope is a node id, a @seed: key or {account: <key>}")


def aut_steps(b, k):
    if not isinstance(b[k], list) or not b[k]: raise forms.Bad("%s has at least one step (its top: the Limits record)" % k)
    for i, s in enumerate(b[k]):
        if k == "on_fail" and isinstance(s, dict) and "when" in s:   # {when, step}: the step runs only when its when is true (failure.*)
            forms._keys(s, ("when", "step"), ("when", "step"), "%s[%d]" % (k, i)); when._when(s["when"], 1, "%s[%d] when" % (k, i)); s = s["step"]
            if not isinstance(s, dict) or s.get("action") not in GUARDED: raise forms.Bad("%s[%d]: a step under a when is one of %s" % (k, i, str(GUARDED)))
        _step(s, "%s[%d]" % (k, i))


def aut_period(b):
    """a create keyed by {period} runs only under an every() trigger of whole minutes, so its key is the start of a slot"""
    e = b["trigger"].get("every") if isinstance(b.get("trigger"), dict) else None
    for k in ("steps", "on_fail"):
        for i, st in enumerate(b.get(k) or []):
            if isinstance(st, dict) and "when" in st and "step" in st: st = st["step"]
            if not (isinstance(st, dict) and st.get("action") == "create" and language_clock.is_period(st.get("key"))): continue
            if not forms.is_int(e): raise forms.Bad("%s[%d]: a create keyed by period runs only under an every() trigger" % (k, i))
            if e % 60: raise forms.Bad("%s[%d]: a create keyed by period needs an every of whole minutes (its key is the slot's start to the minute)" % (k, i))


def aut_needs(n):                                           # what this automation needs above the Limits record's values (within)
    if not isinstance(n, dict) or not n: raise forms.Bad("needs is an object of limit names")
    for k, v in n.items():
        forms._s(k, forms.FIELD, "needs name")
        if not forms.is_int(v) or v < 1: raise forms.Bad("needs.%s is a whole number, at least 1" % k)


def aut_items(b, k, st):
    at = next(i for i, x in enumerate(b.get(k) or []) if x is st or (isinstance(x, dict) and x.get("step") is st))   # this step, by identity
    if k == "on_fail": raise forms.Bad("each_linked items is for steps, never on_fail")
    if copies(st, "answer") or copies(st, "steps"): raise forms.Bad("a step with each_linked items copies no answer (its next items run without the request)")
    before = (b.get("steps") or [])[:at]                       # the require steps a next item runs again
    if any(isinstance(x, dict) and x.get("action") == "require" and (copies(x, "answer") or copies(x, "steps")) for x in before):
        raise forms.Bad("a require step before a step with each_linked items copies no answer (its next items run it again without the request)")


def on_fact(b, fk): return b["trigger"].get("on") == "fact" and b["trigger"].get("fact_kind") == fk


def aut_origin(b):
    if pipeline.copied_of(b) and not on_fact(b, "hook") and not (on_fact(b, "mapped") and pipeline.copied_of(b, pipeline.MAPPED_PERSON)) and not pipeline.own_person_slot(b):
        raise forms.Bad("a create filed in an account named by a copied Person runs only on the broker's hook fact, on a mapped fact copying "
                  "fact.fields.person (a per_person mapping's, which the worker writes), or on a for_each {kind: Person, grant} schedule "
                  "copying the slot's own Person (node) under that same grant")
    if pipeline.maps(b) and not on_fact(b, "hook"):
        raise forms.Bad("a map step runs only on the broker's hook fact (a hook body is the only outside data a map reads)")
    if pipeline.grants(b) and not on_fact(b, "hook") and not (on_fact(b, "mapped") and pipeline.grants_to(b) == {pipeline.MAPPED_PERSON}):
        raise forms.Bad("a grant step runs only on the broker's hook fact, or on a mapped fact giving see to fact.fields.person")
