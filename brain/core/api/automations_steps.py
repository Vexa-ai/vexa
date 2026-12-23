"""automations_steps.py · the shape check of each step action, called by automations._step. Every automations global is read as automations.NAME at call time."""
import re
import automations


def write_fact(x, what):
    automations._keys(x, ("action", "on", "body"), ("action", "on", "body", "source"), what); automations._targets(x["on"], what + " on"); automations._fields(x["body"], what + " body")
    if "source" in x:           # 14 Dec 2026: {copy: "record.<field>"} or {copy: "fact.<field>"} only (automations.SOURCE_FROM); the value is checked at run time
        if not (isinstance(x["source"], dict) and set(x["source"]) == {"copy"} and isinstance(x["source"]["copy"], str) and automations.SOURCE_FROM.match(x["source"]["copy"])):
            raise automations.Bad("%s: source is {copy: \"record.<field>\"} or {copy: \"fact.<field>\"}, one field of the trigger record" % what)


# 12 Dec 2026: one node has (value "exists") or has no (value null) fact of a kind, read as run_as
def require_fact(x, what):
    automations._keys(x, ("action", "on", "fact", "value"), ("action", "on", "fact", "value"), what); automations._target(x["on"], what + " on")
    automations._s(x["fact"], automations.KIND, what + " fact")
    if x["value"] is not None and x["value"] != "exists": raise automations.Bad("%s: a fact's value is null (none) or \"exists\"" % what)


# 30 Nov 2026: one field of one node is a literal, read as run_as; else the run stops here (refused). Writes nothing
def require(x, what):
    automations._keys(x, ("action", "on", "field", "value"), ("action", "on", "field", "value"), what); automations._target(x["on"], what + " on")
    automations._s(x["field"], automations.FIELD, what + " field")
    if automations.is_copy(x["value"]) or automations.is_new(x["value"]) or automations.is_now(x["value"]) or isinstance(x["value"], (dict, list)): raise automations.Bad("%s: value is a literal" % what)


def set_field(x, what):
    automations._keys(x, ("action", "on", "field", "value"), ("action", "on", "field", "value", "from", "newer"), what); automations._targets(x["on"], what + " on")
    if "newer" in x:            # only when newer (25 Nov 2026): {field, value}: set only if value is later than the time in field
        automations._keys(x["newer"], ("field", "value"), ("field", "value"), what + " newer"); automations._s(x["newer"]["field"], automations.FIELD, what + " newer field")
        automations._value(x["newer"]["value"], what + " newer value")
        if x["newer"]["field"] in ("kind", x["field"]): raise automations.Bad("%s: newer names another field than the one set" % what)
    automations._s(x["field"], automations.FIELD, what + " field")
    if x["field"] == "kind": raise automations.Bad("%s: kind cannot be set" % what)
    automations._value(x["value"], what + " value")
    if "from" in x and automations.is_copy(x["from"]): raise automations.Bad("%s: from is a literal" % what)


def create(x, what):
    automations._keys(x, ("action", "in", "key", "body"), ("action", "in", "key", "body", "also_in"), what)
    if automations.is_account(x["in"]): automations._account(x["in"], what + " in")      # rule 23: only create's `in` takes an account
    else: automations._target(x["in"], what + " in")
    if "also_in" in x: automations._target(x["also_in"], what + " also_in")   # 30 Nov 2026: the new node is filed in a second Collection too (a scope the automations walk)
    if automations.is_period(x["key"]): automations.check_period(x["key"], what + " key")   # only under every(): aut_period
    elif automations.is_keyed(x["key"]):
        if "via" in x["key"]: raise automations.Bad("%s: a create's key names where it is made, not a hop (no via)" % what)
        automations._target(x["key"], what + " key")
    elif automations.is_copy(x["key"]): automations._copy(x["key"], what + " key")
    elif automations.is_new(x["key"]): automations._value(x["key"], what + " key")
    else: automations._s(x["key"], automations.KEY, what + " key")
    automations._fields(x["body"], what + " body")
    if not isinstance(x["body"].get("kind"), str) or not automations.KIND.match(x["body"]["kind"]): raise automations.Bad("%s: body names its kind" % what)


def link(x, what):
    a = x["action"]
    automations._keys(x, ("action", "src", "dst", "kind"), ("action", "src", "dst", "kind"), what)
    automations._target(x["src"], what + " src"); automations._target(x["dst"], what + " dst")
    if a == "unlink" and x["kind"] == "see": pass          # a see grant goes (run_as needs change on dst)
    elif not automations.is_int(x["kind"]) or not 100 <= x["kind"] <= 32767: raise automations.Bad("%s: only link kinds 100 and up (unlink: or see)" % what)


# op end (C6), op unend (C10)
def end(x, what):
    automations._keys(x, ("action", "on", "reason"), ("action", "on", "reason"), what)
    automations._target(x["on"], what + " on")
    if not isinstance(x["reason"], str) or not re.match(r"^[a-z][a-z_]{0,31}$", x["reason"]): raise automations.Bad("%s: reason is one word" % what)


# rule 24 (28 Nov 2026): see for the account group of the Person a hook fact names, on a node run_as wrote
def give(x, what):
    automations._keys(x, ("action", "on", "to", "kind"), ("action", "on", "to", "kind"), what)
    automations._target(x["on"], what + " on")
    if x["kind"] != "see": raise automations.Bad("%s: a grant step gives see only" % what)
    automations._keys(x["to"], ("account_group",), ("account_group",), what + " to")
    if not automations.is_copy(x["to"]["account_group"]): raise automations.Bad("%s: to names the account group of a copied Person" % what)
    automations._copy(x["to"]["account_group"], what + " to account_group")
    if set(x["to"]["account_group"]) != {"copy"} or not str(x["to"]["account_group"]["copy"]).startswith("fact."):
        raise automations.Bad("%s: the Person is copied from the hook fact (fact.*) only" % what)


def tally_only(p, what):
    if not isinstance(p, list) or not 1 <= len(p) <= 8 or not all(isinstance(y, str) and 1 <= len(y) <= 64 for y in p) or len(set(p)) != len(p):
        raise automations.Bad("%s: only is 1 to 8 distinct factor names" % what)


def tally(x, what):
    q = [k for k in ("minutes", "microminutes") if k in x]
    if len(q) > 1: raise automations.Bad("%s: minutes or microminutes, not both" % what)
    span = tuple(q) or ("start", "end")
    automations._keys(x, ("action", "on", "table", "inputs") + span, ("action", "on", "table", "inputs", "only", "variant", "close", "outcome") + span, what)
    automations._target(x["on"], what + " on"); automations._target(x["table"], what + " table")
    for k in span: automations._value(x[k], what + " " + k)
    if "variant" in x: automations._s(x["variant"], automations.FIELD, what + " variant")
    if "close" in x and x["close"] is not True: raise automations.Bad("%s: close is true or absent" % what)
    if "outcome" in x:
        if "close" not in x: raise automations.Bad("%s: outcome only with close" % what)
        automations._s(x["outcome"], automations.FIELD, what + " outcome")
    if not isinstance(x["inputs"], dict) or not 1 <= len(x["inputs"]) <= 8: raise automations.Bad("%s inputs is an object of 1 to 8" % what)
    for k, v in x["inputs"].items(): automations._s(k, automations.FIELD, what + " input"); automations._value(v, what + " input " + k)
    if "only" in x: tally_only(x["only"], what)


def request(x, what):
    automations._keys(x, ("action", "connection", "call"), ("action", "connection", "call", "args", "as", "mapping", "on"), what)
    # a literal name, or {copy: record.*} from the node a for_each schedule runs on (checked again at run time)
    if automations.is_copy(x["connection"]): automations._copy(x["connection"], what + " connection")
    else: automations._s(x["connection"], automations.NAME, what + " connection")
    if automations.is_copy(x["call"]): automations._copy(x["call"], what + " call")
    else: automations._s(x["call"], automations.CALL, what + " call")
    args = x.get("args", {})
    if not isinstance(args, dict) or len(args) > 32: raise automations.Bad("%s args is an object of at most 32" % what)
    for k, v in args.items():
        automations._s(k, automations.ARG, what + " argument")
        if automations.NOCOOKIE.search(k): raise automations.Bad("%s: no cookie or session argument (P107)" % what)
        if v == {"copy": "cursor"}: continue
        automations._value(v, what + " argument " + k)
    if "as" in x and x["as"] != "self":
        if automations.is_copy(x["as"]): automations._copy(x["as"], what + " as")
        else: automations._s(x["as"], automations.UUID, what + " as")
    if "mapping" in x and not (isinstance(x["mapping"], str) and (automations.UUID.match(x["mapping"]) or automations.SEED.match(x["mapping"]))):
        raise automations.Bad("%s: mapping is a node id or a @seed: key" % what)
    if "on" in x: automations._target(x["on"], what + " on")


# 12 Dec 2026, back-compatible: a Mapping applied to the hook fact (mapping.v1), under a hook trigger only
def hook(x, what):
    automations._keys(x, ("action", "mapping", "from"), ("action", "mapping", "from"), what)
    if not (isinstance(x["mapping"], str) and (automations.UUID.match(x["mapping"]) or automations.SEED.match(x["mapping"]))): raise automations.Bad("%s: mapping is a node id or a @seed: key" % what)
    f = x["from"]
    if not (isinstance(f, dict) and set(f) == {"copy"} and isinstance(f["copy"], str) and f["copy"].startswith("fact.")): raise automations.Bad("%s: from is a copy of the hook fact (fact.*)" % what)
    automations._copy(f, what + " from")


# 12 Dec 2026: a guarded GET (core/api/fetch.py); its answer is answer.* for the next steps, it writes nothing
def fetch(x, what):
    automations._keys(x, ("action", "url"), ("action", "url"), what); automations._https_loc(x["url"], what + " url")


# 12 Dec 2026: the same GET kept as a node the bytes door serves; create's in, key, body and also_in
def keep_file_from(x, what):
    automations._keys(x, ("action", "url", "in", "key", "body"), ("action", "url", "in", "key", "body", "also_in", "types", "max_px"), what)
    automations._https_loc(x["url"], what + " url")
    automations._step(dict({k: x[k] for k in ("in", "key", "body", "also_in") if k in x}, action="create"), what)
    if automations.is_account(x["in"]): raise automations.Bad("%s: in is a target here" % what)
    if any(k in x["body"] for k in automations.KEPT_BY_STEP): raise automations.Bad("%s: the step itself writes %s" % (what, ", ".join(automations.KEPT_BY_STEP)))
    if "types" in x:
        t = x["types"]
        if not isinstance(t, list) or not 1 <= len(t) <= len(automations.KEEP_TYPES) or len(set(map(str, t))) != len(t) or not set(t) <= set(automations.KEEP_TYPES):
            raise automations.Bad("%s: types is 1 to %d distinct of %s" % (what, len(automations.KEEP_TYPES), ", ".join(automations.KEEP_TYPES)))
    if "max_px" in x and (not automations.is_int(x["max_px"]) or not 16 <= x["max_px"] <= 4096): raise automations.Bad("%s: max_px is a whole number 16 to 4096" % what)


def check_states(x, what):
    automations._keys(x, ("action", "type", "from", "queue"), ("action", "type", "from", "queue"), what); automations._type_name(x["type"], what + " type")
    automations._target(x["from"], what + " from"); automations._target(x["queue"], what + " queue")


def snapshot(x, what):
    automations._keys(x, ("action", "list", "kind", "index_kind", "key", "in"), ("action", "list", "kind", "index_kind", "key", "in", "carry", "report"), what)
    automations._list(x["list"], what + " list"); automations._s(x["kind"], automations.KIND, what + " kind"); automations._s(x["index_kind"], automations.KIND, what + " index_kind")
    if automations.is_copy(x["key"]): automations._copy(x["key"], what + " key")
    else: automations._s(x["key"], automations.KEY, what + " key")
    automations._target(x["in"], what + " in")
    if "carry" in x:
        if not isinstance(x["carry"], list) or not 1 <= len(x["carry"]) <= 16 or len(set(str(k) for k in x["carry"])) != len(x["carry"]):
            raise automations.Bad("%s carry is 1 to 16 distinct field names" % what)
        for k in x["carry"]:
            automations._s(k, automations.FIELD, what + " carry field")
            if k in ("kind", "from", "items", "hash"): raise automations.Bad("%s: snapshot writes %s itself" % (what, k))
    if "report" in x: automations._target(x["report"], what + " report")


def put_copies(x, what):
    a = x["action"]
    automations._keys(x, ("action", "list") + (("report",) if a == "verify" else ()), ("action", "list", "report"), what); automations._list(x["list"], what + " list")
    if "report" in x: automations._target(x["report"], what + " report")
