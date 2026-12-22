"""pkg.automations · Automation and Mapping: behaviour as data, compiled to automation.v1 and mapping.v1 and checked by the
core's own checker (core/api/automations.py) at build, so a package cannot ship one the core refuses.

    class ItemArrives(Automation):
        '''An item the feed sends becomes an Item.'''
        scope = Items                                   # a Collection Base declares, or seed("<key>")
        trigger = fact_on(kind="Connection", fact_kind="hook")
        when = [fact.connection == "example-feed", fact.body.event_type == "item.created"]
        steps = [do.create(in_=Items, key=copy(fact.body.data.id), body={"kind": "Item", "uid": copy(fact.body.data.id)})]
        interval = 3600                                 # seconds it is expected to run in; kept on the Installed record
                                                        # (derived when unset from every(<seconds>): those seconds)

Paths start at record, prev, fact, answer or failure. `x == v`, `!=`, `<`, `<=`, `>`, `>=` become {path, op, value};
exists(p), missing(p), past(p), future(p), isin(p, [...]), contains(p, v), starts_with(p, v) the other ops. `p in NAME` is isin;
`p not in NAME` is one `ne` condition per value (the core has no "not in": every ne holding is the same test), where NAME is a
list the package names once at its top level (NAME = ["...", ...]) or a list written in place. A for_each's when may be the same
[condition, ...] list as an automation's own. In a value: copy(p,
**more) is {"copy": "<path>", ...}, seed("k") the record at a seed key, own_identity() the identity the package's automations run
as (a keyed target's `by`, so no package writes that identity's id), and a class name what it stands for: a Collection its
seed key, a Mapping its seed key, a Connection its name, a Type its name, a LinkKind its code. A trailing underscore on a keyword
is dropped (in_ -> in). Triggers: create_on, change_on, fact_on, end_on, unlink_on (keywords as automation.v1), every(seconds,
for_each={...}).

A hook body mapped onto records (automation.v1 rule 27, mapping.v1 write "fields", 12 Dec 2026): do.map(mapping=<a Mapping>,
from_=copy(fact.body)) under a hook trigger; the Mapping may say write = "fields", rules = {<field>: {"newer": .., "at": ..} |
{"once": True}}, a node {"key": {"space": seed(..), "prefix": ..}} and an account node "in" whose hop names own_identity().

Every automation of a package runs as the package's one identity, made at install: an Identity node at the package's own anchor
(automation-identity:<the id of automations:<folder>>), that lists them all (automation.v1 rule 2), so adding, renaming or
reordering automations keeps it. Its scope is a Collection the identity may change: in practice the package's own, which the
install makes with that right; a Connection that sets one off is filed in that scope. `interval` is Base's, never in the body:
automation.v1 has no field for it.
"""
import ast
import json
import os
import re
import sys
from dataclasses import dataclass, field

from . import livecore
from .load import Refused, cap_when, is_docstring, literal, now_value

ROOTS = ("record", "prev", "fact", "answer", "failure")
CMP = {ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge"}
UNARY = ("exists", "missing", "past", "future")
BINARY = {"isin": "in", "contains": "contains", "starts_with": "starts_with"}
TRIGGERS = {"create_on": "create", "change_on": "change", "fact_on": "fact", "end_on": "end", "unlink_on": "unlink"}
LINES = ("scope", "trigger", "when", "any_of", "steps", "on_fail", "needs", "interval")
MAPPING_LINES = ("each", "key", "cursor", "node", "fields", "as_", "max_items", "next", "per_person", "carry", "links", "write", "rules")
PLACEHOLDER = "00000000-0000-4000-8000-000000000000"
REF = re.compile(r"@(seed|identity):[A-Za-z0-9_:/.\-]+")
ACCOUNT_KEY = re.compile(r"[a-z][a-z0-9_-]{0,63}")       # an account.new key (core/api/connections.py ENTRY_KEY)
ACCOUNT_SCOPE_STUB = "@seed:collection:account-scope"    # what the core's checker reads in place of an account scope


def account_scope(scope):
    """scope = {"account": "<key>"}: the automation runs on records filed in ANY person's own account collection at <key> (an
    account.new the package declares), never one shared collection -> the key, or None for a scope that is one collection"""
    return scope["account"] if isinstance(scope, dict) and set(scope) == {"account"} else None


G3 = ("api/automations.py", "def is_account_scope(")   # the core's checker takes scope {account: <key>}; its worker walks it
AT_HOST = ("api/automations.py", "def at_host(")        # a copy's converter as at_host: the host after a text's one @
NOW_MINUTES = ("api/automations.py", "def check_now(")  # {now: "time", plus_minutes: N}: the worker's time N minutes ahead (core/now-minutes)
PERIOD = ("api/automations.py", "def period_key(")       # a create keyed by {period}: its schedule slot's start (automation.v1 rule 28)
PERIOD_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")   # keyed("<text>", period)'s text: the core's PERIOD_PREFIX


def is_period(x):
    return isinstance(x, dict) and x.get("period") is True and set(x) <= {"period", "prefix"}


def period_steps(body):
    """(part, index, step) of each create keyed by period, in steps and on_fail"""
    for part in ("steps", "on_fail"):
        for i, st in enumerate(body.get(part) or []):
            st = st.get("step", st) if isinstance(st, dict) and "when" in st and "step" in st else st
            if isinstance(st, dict) and st.get("action") == "create" and is_period(st.get("key")):
                yield part, i, st


def periods(x):
    """how many {period} values are anywhere in x"""
    if isinstance(x, dict):
        return (1 if is_period(x) else 0) + sum(periods(v) for v in x.values())
    if isinstance(x, list):
        return sum(periods(v) for v in x)
    return 0


def period_refusal(body):
    """why a period here is not a create's key under every() of whole minutes (the core's own rule 28, said at build so it reads
    the same while the core has no period yet); None when each one is"""
    keys = list(period_steps(body))
    if periods(body) > len(keys):
        return "period is a create's key only: key=period or key=keyed(\"<text>\", period)"
    e = body.get("trigger", {}).get("every") if isinstance(body.get("trigger"), dict) else None
    for part, i, _ in keys:
        if not isinstance(e, int) or isinstance(e, bool):
            return "%s[%d]: a create keyed by period runs only under an every() trigger: there is no slot otherwise" % (part, i)
        if e % 60:
            return "%s[%d]: a create keyed by period needs every() of whole minutes (its key is the slot's start to the minute)" % (part, i)
    return None


def without_period(x):
    """the body with each create's {period} key as a text key: what the pinned core's checker reads before it takes period"""
    if isinstance(x, dict):
        if x.get("action") == "create" and is_period(x.get("key")):
            return dict({k: without_period(v) for k, v in x.items() if k != "key"}, key=x["key"].get("prefix", "period"))
        return {k: without_period(v) for k, v in x.items()}
    if isinstance(x, list):
        return [without_period(v) for v in x]
    return x


def now_minutes(x):
    """True when a {now, plus_minutes} value is anywhere in x"""
    if isinstance(x, dict):
        return ("now" in x and "plus_minutes" in x) or any(now_minutes(v) for v in x.values())
    if isinstance(x, list):
        return any(now_minutes(v) for v in x)
    return False


def without_now_minutes(x):
    """the body with each {now, plus_minutes} as {now}: what the pinned core's checker reads before it takes plus_minutes"""
    if isinstance(x, dict):
        if "now" in x and "plus_minutes" in x:
            return {k: v for k, v in x.items() if k != "plus_minutes"}
        return {k: without_now_minutes(v) for k, v in x.items()}
    if isinstance(x, list):
        return [without_now_minutes(v) for v in x]
    return x


def converters(x):
    """the converters (a copy's `as`) anywhere in a body"""
    if isinstance(x, dict):
        own = {x["as"]} if "copy" in x and isinstance(x.get("as"), str) else set()
        return own.union(*(converters(v) for v in x.values()))
    if isinstance(x, list):
        return set().union(*(converters(v) for v in x)) if x else set()
    return set()


def without_at_host(x):
    """the body with each at_host copy as a plain copy: what the pinned core's checker reads before it takes at_host"""
    if isinstance(x, dict):
        if "copy" in x and x.get("as") == "at_host":
            return {"copy": x["copy"]}
        return {k: without_at_host(v) for k, v in x.items()}
    if isinstance(x, list):
        return [without_at_host(v) for v in x]
    return x


def held(body):
    """why the core could not run this automation as declared today; [] when it can. An account scope waits for the core to
    scope an automation to an account (G3): until then it is carried in the release and written nowhere"""
    k = account_scope(body.get("scope"))
    if k is not None and not livecore.runs(*G3):
        return ["it runs on the records in each person's own account collection «%s», and the brain's core scopes no automation to an account (G3)%s" % (k, livecore.note())]
    if "at_host" in converters(body) and not livecore.runs(*AT_HOST):
        return ["it reads the host after a text's @ (as at_host), and the brain's core has no such converter yet%s" % livecore.note()]
    if now_minutes(body) and not livecore.runs(*NOW_MINUTES):
        return ["it reads the clock minutes ahead (now(minutes=N)), and the brain's core takes no plus_minutes yet (core/now-minutes)%s"
                % livecore.note()]
    if periods(body) and not livecore.runs(*PERIOD):
        return ["it keys a create by its schedule slot (period), and the brain's core has no period key yet (core/period-key)%s"
                % livecore.note()]
    return []


_CORE_AUTOMATIONS = []


def core_automations_has(text):
    """True when the pinned core's automation checker (core/api/automations.py) holds this text"""
    if not _CORE_AUTOMATIONS:
        from .corepath import core_path
        path = core_path("api", "automations.py")
        _CORE_AUTOMATIONS.append(open(path, encoding="utf-8").read() if os.path.exists(path) else "")
    return text in _CORE_AUTOMATIONS[0]
SEALED = ("snapshot", "put_copies")
WRITES = ("write_fact", "set_field", "create", "link", "unlink", "end", "unend", "grant", "tally", "check_states", "project",
          "verify")
OUTSIDE = ("request", "fetch_url", "keep_file_from")   # the steps that reach outside (keep_file_from also keeps what it got, keyed as a create)
REPEATABLE = ("write_fact", "set_field", "create", "link", "unlink", "end", "unend")   # write nothing new when run again (pattern_refusal)


@dataclass
class AutomationSpec:
    class_name: str
    doc: str
    lines: dict = field(default_factory=dict)       # name -> ast value, compiled once the package's names are known
    where: str = ""


def read_automation(classdef, where):
    spec = AutomationSpec(classdef.name, "", where=where)
    for line in classdef.body:
        line_where = "%s line %d" % (where, line.lineno)
        if is_docstring(line):
            spec.doc = " ".join(line.value.value.split())
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(line_where + ": an Automation holds a docstring and `name = ...` lines")
        name = line.targets[0].id
        if name not in LINES:
            raise Refused("%s: an Automation holds %s" % (line_where, ", ".join(LINES)))
        spec.lines[name] = line.value
    if not spec.doc:
        raise Refused(where + ": an Automation needs a docstring: it is its name")
    for need in ("scope", "trigger", "steps"):
        if need not in spec.lines:
            raise Refused("%s: an Automation needs %s" % (where, need))
    interval = interval_of(spec)
    if not (isinstance(interval, int) and not isinstance(interval, bool) and 60 <= interval <= 31622400):
        raise Refused(where + ": interval is whole seconds, 60 to 366 days")
    return spec


def interval_of(spec):
    """the seconds an Automation is expected to run in (health, kept on the Installed record): its own `interval = <seconds>`
    when it sets one, else derived from its trigger: every(N, ...) runs each N seconds, so N. A change, create or fact trigger
    runs when something happens, which says nothing of how often: it sets its interval"""
    if "interval" in spec.lines:
        return literal(spec.lines["interval"], spec.where)
    trigger = spec.lines["trigger"]
    if isinstance(trigger, ast.Call) and getattr(trigger.func, "id", None) == "every" and len(trigger.args) == 1:
        return literal(trigger.args[0], spec.where)
    raise Refused(spec.where + ": an Automation declares its expected interval (health): interval = <seconds>; "
                  "only an every(<seconds>) trigger derives it")


def alternatives(spec):
    """any_of = {"": [do.require(...), ...], "<Suffix>": [do.require(...), ...]}: one rule whose guard is any one of several sets
    of switches, as data. automation.v1 has no "or" across nodes (a require reads one field of one node, against one literal; a
    `when`'s `any` reads only the trigger's own record and fact), so the rule is compiled to one automation per set: the set's
    requires, then the rule's own steps, with the same scope, trigger, when, on_fail and interval. The set at "" keeps the class's
    own key and name; the others are <Class><Suffix>, named after the class with " · <Suffix>". -> {class name: spec}"""
    if "any_of" not in spec.lines:
        return {spec.class_name: spec}
    sets = spec.lines["any_of"]
    if not (isinstance(sets, ast.Dict) and sets.keys and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in sets.keys)):
        raise Refused(spec.where + ': any_of = {"": [do.require(...), ...], "<Suffix>": [...]}')
    suffixes = [k.value for k in sets.keys]
    if "" not in suffixes or len(set(suffixes)) != len(suffixes) or not all(s == "" or re.fullmatch(r"[A-Z][A-Za-z0-9]*", s) for s in suffixes):
        raise Refused(spec.where + ': any_of names one set "" (the class itself) and the others by a distinct CamelCase suffix')
    steps = spec.lines["steps"]
    if not isinstance(steps, ast.List):
        raise Refused(spec.where + ": steps = [do.<action>(...), ...]")
    out = {}
    for suffix, guards in zip(suffixes, sets.values):
        if not (isinstance(guards, ast.List) and guards.elts and all(
                isinstance(g, ast.Call) and isinstance(g.func, ast.Attribute) and g.func.attr == "require"
                and isinstance(g.func.value, ast.Name) and g.func.value.id == "do" for g in guards.elts)):
            raise Refused("%s: each any_of set is a list of do.require(...): a guard, writing nothing" % spec.where)
        lines = {k: v for k, v in spec.lines.items() if k != "any_of"}
        lines["steps"] = ast.List(elts=list(guards.elts) + list(steps.elts), ctx=ast.Load())
        doc = spec.doc if not suffix else "%s · %s" % (spec.doc[:120 - 3 - len(suffix) + 1].rsplit(" ", 1)[0].rstrip(",.:;"), suffix)
        out[spec.class_name + suffix] = AutomationSpec(spec.class_name + suffix, doc, lines, spec.where)
    return out


def read_mapping(classdef, where):
    spec = AutomationSpec(classdef.name, "", where=where)
    for line in classdef.body:
        line_where = "%s line %d" % (where, line.lineno)
        if is_docstring(line):
            spec.doc = " ".join(line.value.value.split())
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(line_where + ": a Mapping holds a docstring and `name = ...` lines")
        name = line.targets[0].id
        if name not in MAPPING_LINES:
            raise Refused("%s: a Mapping holds %s" % (line_where, ", ".join(MAPPING_LINES)))
        spec.lines[name] = line.value
    for need in ("key", "node", "fields"):
        if need not in spec.lines:
            raise Refused("%s: a Mapping needs %s" % (where, need))
    return spec


# ── Reading values, conditions and steps ───────────────────────────────────────────────────────────────────────────────────

class Reader:
    """reads one automation's or mapping's values; name(n) gives what a class name stands for, or None"""

    def __init__(self, name, where, run_as=None):
        self.name, self.where, self.run_as = name, where, run_as

    def path(self, n):
        parts = []
        while isinstance(n, ast.Attribute):
            parts.append(n.attr)
            n = n.value
        if not (isinstance(n, ast.Name) and n.id in ROOTS and parts):
            raise Refused("%s: a path starts at %s" % (self.where, "/".join(ROOTS)))
        return ".".join([n.id] + list(reversed(parts)))

    def value(self, n):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            f = n.func.id
            if f == "copy" and len(n.args) == 1:
                out = {"copy": self.path(n.args[0])}
                out.update({key(k.arg): self.value(k.value) for k in n.keywords})
                return out
            if f == "now":                                              # the worker's clock (core/api/automations.py is_now)
                return now_value(n, self.where)
            if f == "seed" and len(n.args) == 1:
                return "@seed:" + literal(n.args[0], self.where)
            if f == "own_identity" and not n.args and not n.keywords:   # the identity this package's automations run as (its
                if self.run_as is None:                                  # adopted one, or the one made at its anchor): a key's `by`
                    raise Refused("%s: own_identity() is for an automation's steps" % self.where)   # names it, never its literal id
                return self.run_as
            if f == "keyed" and not n.keywords and is_period_name(n.args[-1:]) and len(n.args) in (1, 2):
                if len(n.args) == 1:                                    # keyed(period): the slot's start alone
                    return {"period": True}
                text = literal(n.args[0], self.where)                   # keyed("<text>", period): "<text>:<the slot's start>"
                if not (isinstance(text, str) and PERIOD_TEXT.fullmatch(text)):
                    raise Refused("%s: keyed(\"<text>\", period): the text is 1 to 64 of A-Z a-z 0-9 _ . - (no colon)" % self.where)
                return {"period": True, "prefix": text}
            if f in ("keyed", "keyed_by"):
                raise Refused("%s: %s() keys a Tool's create by its inputs; an Automation keys its create by copy(...) or by its "
                              "schedule slot: do.create(key=copy(<path>) | period | keyed(\"<text>\", period), ...)" % (self.where, f))
            raise Refused("%s: %s() is not allowed in a value" % (self.where, f))
        if isinstance(n, ast.Name) and n.id == "period":                # the schedule slot's start (automation.v1 rule 28)
            return {"period": True}
        if isinstance(n, ast.Name):
            named = self.name(n.id)
            if named is None:
                raise Refused("%s: %s names no Collection, Mapping, Connection, Type or LinkKind" % (self.where, n.id))
            return named
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):   # Conn.events: the event kinds a Connection declares
            named = self.name("%s.%s" % (n.value.id, n.attr))
            if named is None:
                raise Refused("%s: %s.%s names no Connection's declared events" % (self.where, n.value.id, n.attr))
            return named
        if isinstance(n, ast.Dict):
            if any(k is None for k in n.keys):
                raise Refused(self.where + ": no ** in a value")
            return {key(literal(k, self.where)): self.value(v) for k, v in zip(n.keys, n.values)}
        if isinstance(n, (ast.List, ast.Tuple)):
            return [self.value(x) for x in n.elts]
        return literal(n, self.where)

    def values(self, n):
        """the list a membership condition tests against: a named list of the package, or one written in place"""
        out = self.value(n)
        if not (isinstance(out, list) and out and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in out)):
            raise Refused(self.where + ": `in` and `not in` take a list of values: a NAME the package declares, or [...]")
        return out

    def conds(self, n):
        """one condition as the leaves it compiles to: `p not in NAME` is one ne per value, any other condition one leaf"""
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.NotIn):
            path = self.path(n.left)
            return [{"path": path, "op": "ne", "value": v} for v in self.values(n.comparators[0])]
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.In):
            return [{"path": self.path(n.left), "op": "in", "value": self.values(n.comparators[0])}]
        return [self.cond(n)]

    def cond(self, n):
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in CMP:
            return {"path": self.path(n.left), "op": CMP[type(n.ops[0])], "value": self.value(n.comparators[0])}
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            f = n.func.id
            if f in UNARY and len(n.args) == 1:
                return {"path": self.path(n.args[0]), "op": f}
            if f in BINARY and len(n.args) == 2:
                return {"path": self.path(n.args[0]), "op": BINARY[f], "value": self.value(n.args[1])}
        if isinstance(n, ast.Dict):
            return self.value(n)                                    # {"any": [...]}, written as its plain dict
        raise Refused(self.where + ": a condition is `path <op> value`, `path [not] in NAME` or exists/missing/past/future/isin/contains/starts_with")

    def when(self, n):
        if isinstance(n, ast.List):
            return {"all": [leaf for x in n.elts for leaf in self.conds(x)]}
        return self.value(n)

    def for_each(self, n):
        """a trigger's for_each: its plain dict, save a when written as a [condition, ...] list, read as an automation's own"""
        if not isinstance(n, ast.Dict) or any(k is None for k in n.keys):
            return self.value(n)
        return {key(literal(k, self.where)): self.when(v) if literal(k, self.where) == "when" and isinstance(v, ast.List) else self.value(v)
                for k, v in zip(n.keys, n.values)}

    def keywords(self, call):
        return {key(k.arg): self.for_each(k.value) if k.arg == "for_each" else self.value(k.value) for k in call.keywords}

    def step(self, n):
        if isinstance(n, ast.Dict):
            return self.value(n)
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", None) == "do"):
            raise Refused(self.where + ": a step is do.<action>(...)")
        out = {"action": n.func.attr}
        out.update({key(k.arg): self.value(k.value) for k in n.keywords})
        return out

    def trigger(self, n):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in TRIGGERS and not n.args:
            return {"on": TRIGGERS[n.func.id], **self.keywords(n)}
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "every" and len(n.args) == 1:
            return {"every": literal(n.args[0], self.where), **self.keywords(n)}
        raise Refused(self.where + ": trigger = create_on/change_on/fact_on/end_on/unlink_on(...) or every(<seconds>)")


def key(k):
    return k[:-1] if k.endswith("_") else k


def is_period_name(args):
    return len(args) == 1 and isinstance(args[0], ast.Name) and args[0].id == "period"


# ── Compiling ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def automation_body(spec, name, run_as, owner=None):
    """an Automation spec -> (automation.v1 body, interval); refused when the core's checker refuses it, and first when a
    condition list (its when, its for_each's, a step's) holds more than the core takes (owner: <Package>.<class>, in the refusal)"""
    reader = Reader(name, spec.where, run_as)
    body = {"kind": "Automation", "name": spec.doc[:120], "run_as": run_as}
    body["scope"] = reader.value(spec.lines["scope"])
    if isinstance(body["scope"], dict) and not (account_scope(body["scope"]) and ACCOUNT_KEY.fullmatch(account_scope(body["scope"]))):
        raise Refused(spec.where + ': scope = a Collection, or {"account": "<an account.new key>"}')
    body["trigger"] = reader.trigger(spec.lines["trigger"])
    if "when" in spec.lines:
        body["when"] = reader.when(spec.lines["when"])
    steps = spec.lines["steps"]
    if not isinstance(steps, ast.List):
        raise Refused(spec.where + ": steps = [do.<action>(...), ...]")
    body["steps"] = [reader.step(x) for x in steps.elts]
    if "on_fail" in spec.lines:
        on_fail = spec.lines["on_fail"]
        if not isinstance(on_fail, ast.List):
            raise Refused(spec.where + ": on_fail = [do.<action>(...), ...]")
        body["on_fail"] = [reader.step(x) for x in on_fail.elts]
    if "needs" in spec.lines:
        body["needs"] = literal(spec.lines["needs"], spec.where)

    for step in body["steps"] + body.get("on_fail", []):
        inner = step.get("step", step) if isinstance(step, dict) else step
        if inner.get("action") in SEALED:
            raise Refused("%s: a sealed automation runs as a self-held identity the worker makes, never a package's" % spec.where)
        if inner.get("action") == "link" and (not isinstance(inner.get("kind"), int) or inner["kind"] == 110):
            raise Refused("%s: a link step names a LinkKind of code 100 or more, never 110" % spec.where)
    owner = owner or spec.where
    cap_when(owner, "when", body.get("when"))
    if isinstance(body["trigger"], dict) and isinstance(body["trigger"].get("for_each"), dict):
        cap_when(owner, "trigger.for_each.when", body["trigger"]["for_each"].get("when"))
    for part in ("steps", "on_fail"):
        for i, step in enumerate(body.get(part, [])):
            if isinstance(step, dict):
                cap_when(owner, "%s[%d].when" % (part, i), step.get("when"))
    checked = without_at_host(body) if not core_automations_has("def at_host(") else body     # held until the core has it (held)
    checked = without_now_minutes(checked) if not core_automations_has(NOW_MINUTES[1]) else checked   # the same (held)
    why = period_refusal(body)
    if why:
        raise Refused("%s: %s" % (spec.where, why))
    checked = without_period(checked) if not core_automations_has(PERIOD[1]) else checked   # the same (held)
    why = check(dict(checked, scope=ACCOUNT_SCOPE_STUB) if account_scope(checked["scope"]) else checked, "automation")   # the rest, as today's core checks it
    if why:
        raise Refused("%s: the core refuses this automation: %s" % (spec.where, why))
    why = pattern_refusal(body)
    if why:
        raise Refused("%s: %s" % (spec.where, why))
    return body, interval_of(spec)


def pattern_refusal(body):
    """the patterns that keep a run whole on today's core, where each step commits alone and a failed run is run again from its
    first step; None when it keeps them.
    - every write writes nothing new when it runs again: a create keyed by what it makes, a link or unlink (the core answers one
      already there, or gone, with nothing), a set_field (the same value again, or older under `newer`), an end or unend; so a run
      may hold several of these in a row, as Meetings' hook automations do (create the call, then its Transcript, then link them);
    - a fact names the outside event it records (`event_id`, copied from the trigger), so a reader counts the same id once
      (matrix: "each event has its outside id, and the same id twice is one event");
    - any other write (tally, grant, check_states, project, verify) stands alone between outside calls: the next is another
      automation, set off by this one's write;
    - a schedule reads what is there now: without for_each its only steps are requests, whose mapping writes the answer."""
    for part in ("steps", "on_fail"):
        steps = [s.get("step", s) if isinstance(s, dict) and "when" in s and "step" in s else s for s in body.get(part, [])]
        segment = []                                               # the writes since the last outside call
        for step in steps:
            action = step.get("action")
            if action in OUTSIDE:
                segment = []
            elif action in WRITES:
                keyed = action != "create" or (isinstance(step.get("key"), dict) and ("prefix" in step["key"] or is_period(step["key"])))
                segment.append(action if keyed else "create (not keyed)")
                alone = [a for a in segment if a not in REPEATABLE]
                if alone and len(segment) > 1:
                    return ("%s: %s with another write and no outside call between them; it is not safe to run again, so it stands "
                            "alone: the other write is another automation, set off by this one's" % (part, alone[0]))
            if action == "write_fact" and not names_event(step.get("body")):
                return ("%s: a write_fact is written again when the run runs again; name the event it records "
                        "(\"event_id\": copy(fact.event_id)), or make the record with a keyed create" % part)
            if action == "create" and isinstance(step.get("key"), dict) and "new" in step["key"]:
                return "%s: a create keyed by a new id makes a second record when the same thing arrives again; key it by what it is" % part
    trigger = body.get("trigger", {})
    if "every" in trigger and "for_each" not in trigger:
        acting = [s.get("action") for s in body.get("steps", []) if s.get("action") not in OUTSIDE + ("require",)
                  and not (s.get("action") == "create" and is_period(s.get("key")))]   # a create keyed by its slot: one record per slot
        if acting:
            return ("a schedule with no for_each acts on its slot, so a missed slot is lost; read the records with for_each, "
                    "or only request, and let the mapping write")
    return None


def names_event(body):
    """a fact body that names the outside event it records: event_id copied from the trigger's own fact"""
    v = body.get("event_id") if isinstance(body, dict) else None
    return isinstance(v, dict) and set(v) == {"copy"} and v["copy"] in ("fact.event_id", "fact.body.event_id")


def mapping_body(spec, name, title, run_as=None):
    """a Mapping spec -> its mapping.v1 body. run_as: the identity the package's automations run as, for own_identity() in a
    map step's mapping (an account node.in's hop `by`, mapping.v1 12 Dec 2026)"""
    reader = Reader(name, spec.where, run_as)
    body = {"kind": "Mapping", "name": title}
    for line, value in spec.lines.items():
        body[key(line)] = reader.value(value)
    why = check(body, "mapping")
    if why:
        raise Refused("%s: the core refuses this mapping: %s" % (spec.where, why))
    return body


def check(body, what):
    """the core's own check, on the body as the brain will hold it: every seed and identity reference already a node id"""
    from .corepath import core_path
    api = core_path("api")                                                   # brain/core when materialised, else the repo's core/
    if api not in sys.path:
        sys.path.insert(0, api)
    import automations as core
    from .compiler import SPACE_REF                                           # a Collection keyed in a Group's key space
    resolved = json.loads(SPACE_REF.sub(PLACEHOLDER, REF.sub(PLACEHOLDER, json.dumps(body))))
    return core.check_automation(resolved) if what == "automation" else core.check_mapping(resolved)


# ── Install refusals that need the whole package ───────────────────────────────────────────────────────────────────────────

def leaves(when):
    """every leaf of a when, at any depth"""
    if not isinstance(when, dict):
        return []
    if "all" in when or "any" in when:
        return [leaf for item in next(iter(when.values())) for leaf in leaves(item)]
    return [when]


def hook_connection(body):
    """(is it set off by a Connection's hook, the Connection its when pins by name or None)"""
    trigger = body.get("trigger", {})
    if not (trigger.get("on") == "fact" and trigger.get("kind") == "Connection"):
        return False, None
    pinned = [l.get("value") for l in leaves(body.get("when")) if l.get("path") == "fact.connection" and l.get("op") == "eq"]
    return True, (pinned[0] if len(pinned) == 1 and isinstance(pinned[0], str) else None)


def maps_events(body, connection):
    """the event kinds an automation turns into records for one connection: a hook trigger, with a when that names the
    connection and the event kinds"""
    trigger = body.get("trigger", {})
    if not (trigger.get("on") == "fact" and trigger.get("kind") == "Connection" and trigger.get("fact_kind") == "hook"):
        return set()
    found = leaves(body.get("when"))
    if not any(l.get("path") == "fact.connection" and l.get("op") == "eq" and l.get("value") == connection for l in found):
        return set()
    from .connections import EVENT_PATH
    events = set()
    for leaf in found:
        if leaf.get("path") != EVENT_PATH:
            continue
        if leaf.get("op") == "eq":
            events.add(leaf.get("value"))
        elif leaf.get("op") == "in" and isinstance(leaf.get("value"), list):
            events.update(leaf["value"])
    return events


def unmapped(connections, bodies):
    """{connection name: [kept event kinds no automation maps]}"""
    out = {}
    for name, events in connections.items():
        mapped = set().union(*[maps_events(body, name) for body in bodies]) if bodies else set()
        missing = [e for e in events if e not in mapped]
        if missing:
            out[name] = missing
    return out
