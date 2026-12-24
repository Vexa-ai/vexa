"""The steps an automation may take: the shape of each, and what each may say."""

import re

from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language import triggers
from core.api.language import values

ACCOUNT_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")  # a key in a Person's account group's key space (no colon)


def is_account(x): return isinstance(x, dict) and set(x) == {"account", "of", "grant"}


def is_account_scope(x):
    """scope {account: <key>}: the collection at <key> in the key space of any person's own account group, worked out by the worker from
    the key (runs/triggers.py in_account_scope), never read from a field"""
    return isinstance(x, dict) and set(x) == {"account"}


# the same types as runs/open_web.py KEEP_TYPES
KEEP_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif", "image/x-icon", "application/pdf", "text/plain")
KEPT_BY_STEP = ("content", "encoding", "content_type")


def maps(b):
    """the automation has a map step (steps or on_fail)"""
    return any(isinstance(st, dict) and st.get("action") == "map" for k in ("steps", "on_fail") for st in (b.get(k) or []))


def grants(b):
    """the automation has a grant step (steps or on_fail)"""
    return any(isinstance(st, dict) and st.get("action") == "grant" for k in ("steps", "on_fail") for st in (b.get(k) or []))


def grants_to(b):
    """the copied paths every grant step names as its Person (a set; exactly {fact.fields.person} on a mapped fact)"""
    return {str((st.get("to") or {}).get("account_group", {}).get("copy")) for k in ("steps", "on_fail") for st in (b.get(k) or [])
            if isinstance(st, dict) and st.get("action") == "grant" and isinstance((st.get("to") or {}).get("account_group"), dict)}


MAPPED_PERSON = "fact.fields.person"   # the Person a per_person row carries, written by the worker, never the answer


def own_person_slot(b):
    """the own-Person exception, no looser: a schedule {every, for_each {kind: Person, grant: C}} whose every create with a copied `of` in
    its `in` copies exactly the slot's own Person ({copy: node}) and names that same connection C as its `grant`. The worker checks it
    again when the step runs (runs/steps.py own_slot): that Person is ctx.trigger.person, which run() sets only after grant_owner found
    them again with their Grant on C good"""
    t = b.get("trigger") if isinstance(b.get("trigger"), dict) else {}
    fe = t.get("for_each") if isinstance(t.get("for_each"), dict) else {}
    if not triggers.is_schedule(t) or fe.get("kind") != "Person" or not isinstance(fe.get("grant"), str): return False
    ins = copied_ins(b)
    return bool(ins) and all(x["of"] == {"copy": "node"} and x["grant"] == fe["grant"] for x in ins)


def copied_ins(b):
    """the `in` of every create (steps or on_fail) whose `in` is an account with a copied `of`"""
    return [st["in"] for k in ("steps", "on_fail") for st in (b.get(k) or [])
            if isinstance(st, dict) and st.get("action") == "create" and is_account(st.get("in")) and values.is_copy(st["in"].get("of"))]


def copied_of(b, only=None):
    """the automation has a create (steps or on_fail) whose `in` has a copied `of`; only: and every such copy
    is exactly that path"""
    ofs = [x["of"] for x in copied_ins(b)]
    if only is not None: return bool(ofs) and all(o == {"copy": only} for o in ofs)
    return bool(ofs)


def write_fact(x, what):
    forms._keys(x, ("action", "on", "body"), ("action", "on", "body", "source"), what); check._targets(x["on"], what + " on"); check._fields(x["body"], what + " body")
    # {copy: "record.<field>"} or {copy: "fact.<field>"} only (check.SOURCE_FROM); the value is checked at run time
    if "source" in x:
        if not (isinstance(x["source"], dict) and set(x["source"]) == {"copy"} and isinstance(x["source"]["copy"], str) and check.SOURCE_FROM.match(x["source"]["copy"])):
            raise forms.Bad("%s: source is {copy: \"record.<field>\"} or {copy: \"fact.<field>\"}, one field of the trigger record" % what)


# one node has (value "exists") or has no (value null) fact of a kind, read as run_as
def require_fact(x, what):
    forms._keys(x, ("action", "on", "fact", "value"), ("action", "on", "fact", "value"), what); check._target(x["on"], what + " on")
    forms._s(x["fact"], forms.KIND, what + " fact")
    if x["value"] is not None and x["value"] != "exists": raise forms.Bad("%s: a fact's value is null (none) or \"exists\"" % what)


# one field of one node is a literal, read as run_as; else the run stops here (refused). Writes nothing
def require(x, what):
    forms._keys(x, ("action", "on", "field", "value"), ("action", "on", "field", "value"), what); check._target(x["on"], what + " on")
    forms._s(x["field"], forms.FIELD, what + " field")
    if values.is_copy(x["value"]) or values.is_new(x["value"]) or clock.is_now(x["value"]) or isinstance(x["value"], (dict, list)): raise forms.Bad("%s: value is a literal" % what)


def set_field(x, what):
    forms._keys(x, ("action", "on", "field", "value"), ("action", "on", "field", "value", "from", "newer"), what); check._targets(x["on"], what + " on")
    if "newer" in x:  # only when newer: {field, value}: set only if value is later than the time in field
        forms._keys(x["newer"], ("field", "value"), ("field", "value"), what + " newer"); forms._s(x["newer"]["field"], forms.FIELD, what + " newer field")
        check._value(x["newer"]["value"], what + " newer value")
        if x["newer"]["field"] in ("kind", x["field"]): raise forms.Bad("%s: newer names another field than the one set" % what)
    forms._s(x["field"], forms.FIELD, what + " field")
    if x["field"] == "kind": raise forms.Bad("%s: kind cannot be set" % what)
    check._value(x["value"], what + " value")
    if "from" in x and values.is_copy(x["from"]): raise forms.Bad("%s: from is a literal" % what)


def create(x, what):
    forms._keys(x, ("action", "in", "key", "body"), ("action", "in", "key", "body", "also_in"), what)
    if is_account(x["in"]): check._account(x["in"], what + " in")  # only create's `in` takes an account
    else: check._target(x["in"], what + " in")
    if "also_in" in x: check._target(x["also_in"], what + " also_in")  # the new node is filed in a second Collection too (a scope the automations walk)
    if clock.is_period(x["key"]): clock.check_period(x["key"], what + " key")   # only under every(): aut_period
    elif values.is_keyed(x["key"]):
        if "via" in x["key"]: raise forms.Bad("%s: a create's key names where it is made, not a hop (no via)" % what)
        check._target(x["key"], what + " key")
    elif values.is_copy(x["key"]): check._copy(x["key"], what + " key")
    elif values.is_new(x["key"]): check._value(x["key"], what + " key")
    else: forms._s(x["key"], forms.KEY, what + " key")
    check._fields(x["body"], what + " body")
    if not isinstance(x["body"].get("kind"), str) or not forms.KIND.match(x["body"]["kind"]): raise forms.Bad("%s: body names its kind" % what)


def link(x, what):
    a = x["action"]
    forms._keys(x, ("action", "src", "dst", "kind"), ("action", "src", "dst", "kind"), what)
    check._target(x["src"], what + " src"); check._target(x["dst"], what + " dst")
    if a == "unlink" and x["kind"] == "see": pass          # a see grant goes (run_as needs change on dst)
    elif not forms.is_int(x["kind"]) or not 100 <= x["kind"] <= 32767: raise forms.Bad("%s: only link kinds 100 and up (unlink: or see)" % what)


# the actions end and unend
def end(x, what):
    forms._keys(x, ("action", "on", "reason"), ("action", "on", "reason"), what)
    check._target(x["on"], what + " on")
    if not isinstance(x["reason"], str) or not re.match(r"^[a-z][a-z_]{0,31}$", x["reason"]): raise forms.Bad("%s: reason is one word" % what)


# see for the account group of the Person a hook fact names, on a node run_as wrote
def give(x, what):
    forms._keys(x, ("action", "on", "to", "kind"), ("action", "on", "to", "kind"), what)
    check._target(x["on"], what + " on")
    if x["kind"] != "see": raise forms.Bad("%s: a grant step gives see only" % what)
    forms._keys(x["to"], ("account_group",), ("account_group",), what + " to")
    if not values.is_copy(x["to"]["account_group"]): raise forms.Bad("%s: to names the account group of a copied Person" % what)
    check._copy(x["to"]["account_group"], what + " to account_group")
    if set(x["to"]["account_group"]) != {"copy"} or not str(x["to"]["account_group"]["copy"]).startswith("fact."):
        raise forms.Bad("%s: the Person is copied from the hook fact (fact.*) only" % what)


def tally_only(p, what):
    if not isinstance(p, list) or not 1 <= len(p) <= 8 or not all(isinstance(y, str) and 1 <= len(y) <= 64 for y in p) or len(set(p)) != len(p):
        raise forms.Bad("%s: only is 1 to 8 distinct factor names" % what)


def tally(x, what):
    q = [k for k in ("minutes", "microminutes") if k in x]
    if len(q) > 1: raise forms.Bad("%s: minutes or microminutes, not both" % what)
    span = tuple(q) or ("start", "end")
    forms._keys(x, ("action", "on", "table", "inputs") + span, ("action", "on", "table", "inputs", "only", "variant", "close", "outcome") + span, what)
    check._target(x["on"], what + " on"); check._target(x["table"], what + " table")
    for k in span: check._value(x[k], what + " " + k)
    if "variant" in x: forms._s(x["variant"], forms.FIELD, what + " variant")
    if "close" in x and x["close"] is not True: raise forms.Bad("%s: close is true or absent" % what)
    if "outcome" in x:
        if "close" not in x: raise forms.Bad("%s: outcome only with close" % what)
        forms._s(x["outcome"], forms.FIELD, what + " outcome")
    if not isinstance(x["inputs"], dict) or not 1 <= len(x["inputs"]) <= 8: raise forms.Bad("%s inputs is an object of 1 to 8" % what)
    for k, v in x["inputs"].items(): forms._s(k, forms.FIELD, what + " input"); check._value(v, what + " input " + k)
    if "only" in x: tally_only(x["only"], what)


def request(x, what):
    forms._keys(x, ("action", "connection", "call"), ("action", "connection", "call", "args", "as", "mapping", "on"), what)
    # a literal name, or {copy: record.*} from the node a for_each schedule runs on (checked again at run time)
    if values.is_copy(x["connection"]): check._copy(x["connection"], what + " connection")
    else: forms._s(x["connection"], forms.NAME, what + " connection")
    if values.is_copy(x["call"]): check._copy(x["call"], what + " call")
    else: forms._s(x["call"], forms.CALL, what + " call")
    args = x.get("args", {})
    if not isinstance(args, dict) or len(args) > 32: raise forms.Bad("%s args is an object of at most 32" % what)
    for k, v in args.items():
        forms._s(k, forms.ARG, what + " argument")
        if forms.NOCOOKIE.search(k): raise forms.Bad("%s: no cookie or session argument (P107)" % what)
        if v == {"copy": "cursor"}: continue
        check._value(v, what + " argument " + k)
    if "as" in x and x["as"] != "self":
        if values.is_copy(x["as"]): check._copy(x["as"], what + " as")
        else: forms._s(x["as"], forms.UUID, what + " as")
    if "mapping" in x and not (isinstance(x["mapping"], str) and (forms.UUID.match(x["mapping"]) or forms.SEED.match(x["mapping"]))):
        raise forms.Bad("%s: mapping is a node id or a @seed: key" % what)
    if "on" in x: check._target(x["on"], what + " on")


def agent(x, what):
    """a model works on one record with declared tools, inside a budget (runs/agent_step.py)"""
    forms._keys(x, ("action", "prompt", "tools", "model", "as", "budget", "writes"), ("action", "prompt", "tools", "model", "as", "budget", "writes", "on"), what)
    if values.is_copy(x["prompt"]): check._copy(x["prompt"], what + " prompt")
    elif not isinstance(x["prompt"], str) or not 1 <= len(x["prompt"]) <= 4000: raise forms.Bad("%s: prompt is a text of 1 to 4000 characters, or a copy of one" % what)
    forms._s(x["model"], forms.NAME, what + " model")
    if x["as"] != "self":
        if values.is_copy(x["as"]): check._copy(x["as"], what + " as")
        else: forms._s(x["as"], forms.UUID, what + " as")
    for k, most, form in (("tools", 32, forms.NAME), ("writes", 16, forms.KIND)):
        if not isinstance(x[k], list) or len(x[k]) > most or len({str(y) for y in x[k]}) != len(x[k]): raise forms.Bad("%s: %s is a list of at most %d distinct names" % (what, k, most))
        for y in x[k]: forms._s(y, form, what + " " + k)
    forms._keys(x["budget"], ("turns", "cents"), ("turns", "cents"), what + " budget")
    for k, most in (("turns", 64), ("cents", 10000)):
        if not forms.is_int(x["budget"][k]) or not 1 <= x["budget"][k] <= most: raise forms.Bad("%s: budget %s is a whole number from 1 to %d" % (what, k, most))
    if "on" in x: check._target(x["on"], what + " on")


# a Mapping applied to the hook fact, under a hook trigger only
def hook(x, what):
    forms._keys(x, ("action", "mapping", "from"), ("action", "mapping", "from"), what)
    if not (isinstance(x["mapping"], str) and (forms.UUID.match(x["mapping"]) or forms.SEED.match(x["mapping"]))): raise forms.Bad("%s: mapping is a node id or a @seed: key" % what)
    f = x["from"]
    if not (isinstance(f, dict) and set(f) == {"copy"} and isinstance(f["copy"], str) and f["copy"].startswith("fact.")): raise forms.Bad("%s: from is a copy of the hook fact (fact.*)" % what)
    check._copy(f, what + " from")


# a guarded GET (core/api/runs/open_web.py); its answer is answer.* for the next steps, it writes nothing
def fetch(x, what):
    forms._keys(x, ("action", "url"), ("action", "url"), what); check._https_loc(x["url"], what + " url")


# the same GET kept as a node the bytes door serves; create's in, key, body and also_in
def keep_file_from(x, what):
    forms._keys(x, ("action", "url", "in", "key", "body"), ("action", "url", "in", "key", "body", "also_in", "types", "max_px"), what)
    check._https_loc(x["url"], what + " url")
    check._step(dict({k: x[k] for k in ("in", "key", "body", "also_in") if k in x}, action="create"), what)
    if is_account(x["in"]): raise forms.Bad("%s: in is a target here" % what)
    if any(k in x["body"] for k in KEPT_BY_STEP): raise forms.Bad("%s: the step itself writes %s" % (what, ", ".join(KEPT_BY_STEP)))
    if "types" in x:
        t = x["types"]
        if not isinstance(t, list) or not 1 <= len(t) <= len(KEEP_TYPES) or len(set(map(str, t))) != len(t) or not set(t) <= set(KEEP_TYPES):
            raise forms.Bad("%s: types is 1 to %d distinct of %s" % (what, len(KEEP_TYPES), ", ".join(KEEP_TYPES)))
    if "max_px" in x and (not forms.is_int(x["max_px"]) or not 16 <= x["max_px"] <= 4096): raise forms.Bad("%s: max_px is a whole number 16 to 4096" % what)


def snapshot(x, what):
    forms._keys(x, ("action", "list", "kind", "index_kind", "key", "in"), ("action", "list", "kind", "index_kind", "key", "in", "carry", "report"), what)
    check._list(x["list"], what + " list"); forms._s(x["kind"], forms.KIND, what + " kind"); forms._s(x["index_kind"], forms.KIND, what + " index_kind")
    if values.is_copy(x["key"]): check._copy(x["key"], what + " key")
    else: forms._s(x["key"], forms.KEY, what + " key")
    check._target(x["in"], what + " in")
    if "carry" in x:
        if not isinstance(x["carry"], list) or not 1 <= len(x["carry"]) <= 16 or len(set(str(k) for k in x["carry"])) != len(x["carry"]):
            raise forms.Bad("%s carry is 1 to 16 distinct field names" % what)
        for k in x["carry"]:
            forms._s(k, forms.FIELD, what + " carry field")
            if k in ("kind", "from", "items", "hash"): raise forms.Bad("%s: snapshot writes %s itself" % (what, k))
    if "report" in x: check._target(x["report"], what + " report")


def put_copies(x, what):
    a = x["action"]
    forms._keys(x, ("action", "list") + (("report",) if a == "verify" else ()), ("action", "list", "report"), what); check._list(x["list"], what + " list")
    if "report" in x: check._target(x["report"], what + " report")
