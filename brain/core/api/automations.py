"""automations.py · automations and mappings as data (contracts shared/contracts/automation.v1, mapping.v1, broker.v1, sealed by
). Nothing here runs anything a node holds: it reads data and answers data.

  check_automation(body)  -> None | why       the body fits automation.v1 (same rules as automation.schema.json)
  check_mapping(body)     -> None | why       the body fits mapping.v1
  check_request(body), check_answer(body)     broker.v1 request / answer
  holds(when, ctx)        -> bool             a `when` against {record, prev, fact}
  value(v, ctx, cursor)   -> (ok, value)      a literal, a copied path, or an op tree (automations_ops); ok False when absent
  apply_mapping(m, answer)-> (cursor, items)  items: [(key, fields, skipped)], copied and converted, never computed; with nodes: + (ats, {nodes, item})
  tally(table, start, end, inputs, only) -> fields  a total from a table node's data (the one arithmetic action, below)

The validators are checked against every golden of the three contracts by automations_test.py (shared/checks/check): the schema and this code
must give the same verdict, so the implementation cannot drift from what was sealed. No library: the image carries none for it."""
import datetime, re
import automations_check, automations_mapping, automations_ops, automations_reduce, automations_steps, automations_tally

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")   # \Z, not $: $ also matches before a trailing newline (review 2)
SEED = re.compile(r"^@seed:[a-z0-9][a-z0-9:_.-]{0,127}$")
NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
CALL = NAME
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KIND = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
PATH = re.compile(r"^(record|prev|fact|answer|failure|trigger)(\.[A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$")   # failure: on_fail only (worker.run); trigger: a grant trigger only (trigger.person)
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_.-]{0,127}$")
NAME_IN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_./-]{0,127}$")   # snapshot: an item's name (may carry a slash)
SEALED_STEPS = ("snapshot", "put_copies")                       # an automation with one of these is sealed
SEALED_ONLY = SEALED_STEPS + ("verify",)                        # and has only these
ARG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
NOCOOKIE = re.compile(r"[Cc][Oo][Oo][Kk][Ii][Ee]|[Ss][Ee][Ss][Ss][Ii][Oo][Nn]")
NOSEND = re.compile(r"(^|[._-])send([._-]|$)")
TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
LONG_FRAC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{7,}(Z|[+-]\d{2}:\d{2})$")   # predicate.v1: at most 6 fraction digits
MSEG = r"[A-Za-z_$][A-Za-z0-9_$-]{0,63}"
MPATH = re.compile(r"^%s(\.%s){0,7}$" % (MSEG, MSEG))
NEXT_PATH = re.compile(r"^(answer|items|cursor)(\.%s){0,6}\Z" % MSEG)   # 15 Dec 2026: what a get in next.cursor or next.keep reads
MEACH = re.compile(r"^((%s\.){0,7}%s)?\[\*\]\Z" % (MSEG, MSEG))   # 14 Dec 2026: a bare [*] is the answer's root, a JSON array; \Z: no trailing newline
OPS = ("eq", "ne", "lt", "le", "gt", "ge", "in", "contains", "starts_with", "exists", "missing", "past", "future")
WITHIN = ("past_within", "future_within")              # value: whole seconds 1..31622400 (366 days)
FIND_OPS = OPS + WITHIN                                # predicate.v1's set (its $defs/op), for find's where; OPS is automation.v1's
NOVALUE = ("exists", "missing", "past", "future")      # past / future (25 Nov 2026): a time (RFC 3339 with a zone, or whole Unix seconds)
TIMES = tuple(10 ** i for i in range(1, 10))           # a multiplied copy: a whole number times 10..10^9, exactly (25 Nov 2026)
CONVERTERS = ("string", "int", "time", "bool", "url", "self_status", "link", "link_word", "int_list")
INT_LIST_MAX = 64                                      # int_list (12 Dec 2026): a list of at most this many whole numbers, each as "int" reads it
LINK_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){1,8}$")
LINK_PATH = re.compile(r"^/[A-Za-z0-9._~/-]{0,99}$")
LINK_SCAN = (64, 20000)   # link: at most this many texts under the path, each read up to this many characters
SELF_STATUS = ("accepted", "tentative", "declined", "needsAction")   # cal.2 (1 Dec 2026): the self attendee's answer
URL_IN_TEXT = re.compile(r"https://[A-Za-z0-9.-]{1,253}(?::[0-9]{1,5})?(?:/[^\s<>\"']{0,1000})?")
LITERAL_MAX = 120                                      # mapping.v1 literal field (13 Dec 2026): a string value's top, as the mapping's name
RESERVED = ("kind", "source", "request_id", "mapping", "skipped")
WRITES = ("facts", "fields")                           # mapping.v1 write (12 Dec 2026): a mapped fact per item (default), or the node's own fields
# Policy limits are not here: every count and horizon comes from the operator's Limits record (limits.py; within() checks an
# automation against it, effective() applies its `needs`). This file checks only shapes.

# 14 Dec 2026, write_fact.source (back-compatible): a fact step may set the written fact's source by copying ONE field of the trigger
# record itself ({copy: "record.<field>"} or {copy: "fact.<field>"}; not a literal, a template or a deeper path). At run time the
# copied value must be a string that starts with one of these fixed prefixes, then 3..200 characters of SOURCE_TAIL, the whole value
# matched (fullmatch); anything else refuses the step and nothing is written. Every other fact an automation writes keeps
# automation:<id>. The prefixes are generic provenance markers (a reviewer's verdict, a build's record), not the prefixes the worker
# itself trusts (from_hook's hook writer prefix, a report's own automation: fact).
SOURCE_PREFIXES = ("review:", "build:")
SOURCE_FROM = re.compile(r"^(record|fact)\.[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
SOURCE_TAIL = re.compile(r"[A-Za-z0-9._/:#-]{3,200}")


def copied_source(x):
    """the fact source a write_fact.source copy may set: x when it is a string of one SOURCE_PREFIXES prefix then SOURCE_TAIL, whole;
    else None (the step is refused: fail closed)"""
    if not isinstance(x, str): return None
    for p in SOURCE_PREFIXES:
        if x.startswith(p) and SOURCE_TAIL.fullmatch(x[len(p):]): return x
    return None


class Bad(Exception):
    pass


def _s(x, rx, what):
    if not isinstance(x, str) or not rx.match(x): raise Bad("%s is not valid: %r" % (what, x))


TYPE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def _type_name(x, what):
    if not isinstance(x, str) or not TYPE_NAME.match(x): raise Bad("%s is a Type's name" % what)


def _keys(d, need, allowed, what):
    if not isinstance(d, dict): raise Bad("%s is an object" % what)
    for k in need:
        if k not in d: raise Bad("%s needs %s" % (what, k))
    for k in d:
        if k not in allowed: raise Bad("%s may not carry %s" % (what, k))


def is_int(x): return isinstance(x, int) and not isinstance(x, bool)


def is_copy(x): return isinstance(x, dict) and "copy" in x


def is_times(x): return isinstance(x, dict) and set(x) == {"copy", "times"}


MULTIPLIED_KEYS = ("copy", "by", "times", "per")


def is_multiplied(x):
    """copies multiplied (14 Dec 2026): {copy, by: [paths], times?, per?} -> the whole number at copy, times each whole number at by,
    times 10^k, floor-divided by per: exact whole numbers only"""
    return isinstance(x, dict) and "copy" in x and ("by" in x or "per" in x) and set(x) <= set(MULTIPLIED_KEYS)


def is_new(x): return isinstance(x, dict) and "new" in x


def is_now(x): return isinstance(x, dict) and "now" in x and "copy" not in x


PERIOD_KEYS = ("period", "prefix")
PERIOD_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PERIOD_FORM = "%Y-%m-%dT%H:%MZ"   # the slot's start in UTC to the minute, e.g. 2026-12-21T00:00Z
PERIOD_SLOT = re.compile(r"^every/([0-9]+)/([0-9]+)(/|$)")   # a schedule item's trigger: every/<seconds>/<slot>[/<node> | /retry/<n>]


def is_period(x):
    """{period: true} or {period: true, prefix: <text>} (19 Dec 2026): a create's key in an every() automation, the start of the
    slot the run belongs to; the checker accepts it there only, and refuses it as a value anywhere else"""
    return isinstance(x, dict) and x.get("period") is True and set(x) <= set(PERIOD_KEYS)


def check_period(x, what):
    if "prefix" in x: _s(x["prefix"], PERIOD_PREFIX, what + " prefix")


def period_key(k, ctx):
    """(ok, key) for a {period} key: the start of the slot this run's work item was queued for, from the item itself (its trigger
    every/<seconds>/<slot> and its input's slot and at, which agree), formatted PERIOD_FORM, after prefix and a colon when given.
    Not the clock: a late run, a retry of the slot and a second claim of the item all get the same key. ok False when the item is
    not a schedule slot's or its fields disagree"""
    ib = ctx.get("item_body") if isinstance(ctx, dict) else None
    inp = ib.get("input") if isinstance(ib, dict) else None
    m = PERIOD_SLOT.match(ib["trigger"]) if isinstance(ib, dict) and isinstance(ib.get("trigger"), str) else None
    if not (m and isinstance(inp, dict) and is_int(inp.get("slot")) and is_int(inp.get("at"))): return (False, None)
    e, slot = int(m.group(1)), int(m.group(2))
    if e < 60 or e % 60 or inp["slot"] != slot or inp["at"] != slot * e: return (False, None)
    t = datetime.datetime.fromtimestamp(inp["at"], datetime.timezone.utc).strftime(PERIOD_FORM)
    return True, ("%s:%s" % (k["prefix"], t) if "prefix" in k else t)


def _copy(x, what):
    if x == {"copy": "node"}: return              # the trigger node's own id (a create's body may point at it: 30 Nov 2026)
    if is_as(x):                                  # a copied value converted by one fixed converter (CONVERT)
        _s(x["copy"], PATH, what + " path")
        if x["as"] != "link":
            if set(x) != {"copy", "as"}: raise Bad("%s: %s is copy and as only" % (what, x["as"]))
            return
        h = x.get("hosts")                        # link (12 Dec 2026): the first https link on one of hosts (or under one), in order
        if not isinstance(h, list) or not 1 <= len(h) <= 8 or len(set(h)) != len(h): raise Bad("%s: link's hosts are 1 to 8 names" % what)
        for n in h: _s(n, LINK_HOST, what + " host")
        if "path_prefix" in x: _s(x["path_prefix"], LINK_PATH, what + " path_prefix")
        return
    _keys(x, ("copy",), ("copy",), what); _s(x["copy"], PATH, what + " path")


CONVERT = ("epoch_ms", "link", "at_host")   # epoch_ms: whole thousandths of a second since 1970 (a number or a digit string) as an RFC 3339 UTC time;
# link (12 Dec 2026): {copy, as: "link", hosts: [1..8 names], path_prefix?}: the first https link, in order, in the texts under the
# path whose host is one of hosts or under one, and whose path starts with path_prefix (default "/") and goes on past it. Anything else is
# absent: no guess. at_host (12 Dec 2026): {copy, as: "at_host"}: the text after a text's one @, lowercased, when it is a host name
# (AT_HOST); anything else (no @, two, nothing before it, a space before it, not a text) is absent.
AT_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){1,8}$")


def at_host(x):
    """the host name after a text's one @, lowercased, or None: exactly one @, something with no space before it, a host name after it"""
    if not isinstance(x, str) or len(x) > 254 or x.count("@") != 1: return None
    before, host = x.strip().split("@")
    host = host.lower()
    return host if before and not any(c.isspace() for c in before) and AT_HOST.match(host) else None


def is_as(x): return isinstance(x, dict) and {"copy", "as"} <= set(x) <= {"copy", "as", "hosts", "path_prefix"} and x.get("as") in CONVERT


NOW_KEYS = ("now", "plus_days", "plus_minutes")


def check_now(x, what):
    """{now: "time"}, {now: "time", plus_days: N} or {now: "time", plus_minutes: N}: raises Bad unless x is one of them.
    2 Dec 2026: plus_days, the time N whole days ahead (1 to 366): a bounded window end, e.g. a read's window end (an argument
    such as timeMax), so an event that repeats with no end cannot expand without limit. 13 Dec 2026: plus_minutes, N whole
    minutes ahead (at least 1), e.g. the end of a wait of a few minutes; not with plus_days. The tops are the Limits record's (now_plus_days,
    now_plus_minutes: within, now_too_far)."""
    _keys(x, ("now",), NOW_KEYS, what)
    if x["now"] != "time": raise Bad("%s: now is time" % what)
    if "plus_days" in x and "plus_minutes" in x: raise Bad("%s: plus_days or plus_minutes, not both" % what)
    if "plus_days" in x and not (is_int(x["plus_days"]) and x["plus_days"] >= 1): raise Bad("%s: plus_days is a whole number of days, at least 1 (its top: the Limits record)" % what)
    if "plus_minutes" in x and not (is_int(x["plus_minutes"]) and x["plus_minutes"] >= 1): raise Bad("%s: plus_minutes is a whole number of minutes, at least 1 (its top: the Limits record)" % what)


def now_too_far(x, lim):
    """why a checked {now, ...} value reaches past the Limits record's tops, or None"""
    if x.get("plus_days", 0) > lim["now_plus_days"]: return "plus_days %d is above now_plus_days %d" % (x["plus_days"], lim["now_plus_days"])
    if x.get("plus_minutes", 0) > lim["now_plus_minutes"]: return "plus_minutes %d is above now_plus_minutes %d" % (x["plus_minutes"], lim["now_plus_minutes"])
    return None


def clock_of(ctx):
    """the one clock of the run ctx belongs to (worker.run sets it, Unix seconds, under a key no path can name), as a UTC time; outside a
    run: this process's own clock, now"""
    t = ctx.get("_clock") if isinstance(ctx, dict) else None
    return datetime.datetime.now(datetime.timezone.utc) if t is None else datetime.datetime.fromtimestamp(t, datetime.timezone.utc)


def now_time(v, clock=None):
    """the time a {now, ...} value names, from clock (the run's, clock_of; none: this process's own), RFC 3339 UTC to the second; None when v is not a valid one
    (the same bounds as check_now; plus_minutes at most 366 days of minutes, as plus_days)"""
    if not (isinstance(v, dict) and v.get("now") == "time" and set(v) <= set(NOW_KEYS)) or ("plus_days" in v and "plus_minutes" in v): return None
    d, m = v.get("plus_days", 0), v.get("plus_minutes", 0)
    if "plus_days" in v and not (is_int(d) and 1 <= d <= 366): return None
    if "plus_minutes" in v and not (is_int(m) and 1 <= m <= 366 * 1440): return None
    return ((clock or datetime.datetime.now(datetime.timezone.utc)) + datetime.timedelta(days=d, minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _value(x, what):
    if is_period(x): raise Bad("%s: {period: true} is a create's key only, under an every() trigger" % what)
    if automations_ops.is_op(x):  # an op tree (14 Dec 2026): {op, args}, the fixed op set of automations_ops; its args are values
        automations_ops.check(x, what, _value, PATH)
        return
    if is_now(x):               # the time the worker runs the step (1 Dec 2026): {now: "time"}, RFC 3339 UTC to the second
        check_now(x, what)
        return
    if is_new(x):               # a fresh uuid, fixed by the work item (bind_new): {new: "uuid"}, or {new: "uuid", name}: one id shared by name across the item's steps
        _keys(x, ("new",), ("new", "name"), what)
        if x["new"] != "uuid": raise Bad("%s: new is uuid" % what)
        if "name" in x: _s(x["name"], FIELD, what + " name")
        return
    if is_multiplied(x):           # copied whole numbers multiplied together, times 10^k, floor-divided by a whole number (14 Dec 2026)
        _s(x["copy"], PATH, what + " path")
        by = x.get("by", [])
        if not isinstance(by, list) or len(by) > 3: raise Bad("%s: by is a list of at most 3 paths" % what)
        for b in by: _s(b, PATH, what + " by path")
        if "times" in x and (not is_int(x["times"]) or x["times"] not in TIMES): raise Bad("%s: times is 10, 100, ... or 10^9" % what)
        if "per" in x and not (is_int(x["per"]) and 1 <= x["per"] <= 10 ** 6): raise Bad("%s: per is a whole number from 1 to 10^6" % what)
        return
    if is_times(x):             # a whole number copied and multiplied by a literal power of ten (x100, x1000, ...): exact
        _s(x["copy"], PATH, what + " path")
        if not is_int(x["times"]) or x["times"] not in TIMES: raise Bad("%s: times is 10, 100, ... or 10^9" % what)
        return
    if is_copy(x): _copy(x, what)


def _fields(d, what):
    if not isinstance(d, dict) or len(d) > 32: raise Bad("%s is an object of at most 32 fields" % what)
    for k, v in d.items(): _s(k, FIELD, what + " field"); _value(v, what + "." + k)


def is_keyed(x): return isinstance(x, dict) and set(x) in ({"key", "space", "prefix"}, {"key", "space", "prefix", "via"}, {"key", "space", "prefix", "via", "by"})


ACCOUNT_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")   # rule 23: a key in a Person's account group's key space (no colon)


def is_account(x): return isinstance(x, dict) and set(x) == {"account", "of", "grant"}


def is_account_scope(x):
    """scope {account: <key>} (12 Dec 2026): the collection at <key> in the key space of any person's own account group, worked out
    by the worker from the key (worker.account_scope), never read from a field"""
    return isinstance(x, dict) and set(x) == {"account"}


def _account(x, what):
    """rule 23 (27 Nov 2026): create's `in` may be {account, of, grant}: the Collection at <account> in the key space of the account
    group of the Person `of` names, worked out and checked by the worker (worker.account_in). `of` is a keyed target with via and by,
    or a copy (only under a hook fact trigger, a mapped one copying fact.fields.person, or a for_each.grant schedule over Persons
    copying the slot's own Person: _automation, own_person_slot)"""
    _keys(x, ("account", "of", "grant"), ("account", "of", "grant"), what)
    _s(x["account"], ACCOUNT_KEY, what + " account")
    _s(x["grant"], NAME, what + " grant")
    if is_copy(x["of"]): return _copy(x["of"], what + " of")
    if not (is_keyed(x["of"]) and "via" in x["of"] and "by" in x["of"]): raise Bad("%s: of is a keyed target with via and by, or a copy" % what)
    _target(x["of"], what + " of")


def _target(x, what):
    if x == "record": return
    if is_copy(x): return _copy(x, what)
    if is_keyed(x):     # a node found by its key in one identity's key space (25 Nov 2026): core_key_id(space, prefix:key); read only
        _value(x["key"], what + " key"); _s(x["prefix"], FIELD, what + " prefix")
        if "via" in x: _s(x["via"], FIELD, what + " via")   # the node id that node carries in this field (one hop, e.g. an outside id to its record)
        if "by" in x: _s(x["by"], UUID, what + " by")       # rule 19 (27 Nov 2026): the hop counts only that node's revision by this identity
        if is_keyed(x["space"]) or not (x["space"] == "record" or is_copy(x["space"]) or isinstance(x["space"], str)): raise Bad("%s space is a node" % what)
        return _target(x["space"], what + " space")
    if isinstance(x, str) and (SEED.match(x) or UUID.match(x)): return
    raise Bad("%s is record, a copy, a @seed: key or a node id" % what)


def _each_linked(x, what):
    _keys(x, ("each_linked",), ("each_linked",), what); e = x["each_linked"]; w = what + " each_linked"
    _keys(e, ("to", "link", "direction", "kind"), ("to", "link", "direction", "kind", "where", "items"), w)
    _target(e["to"], w + " to")
    if not is_int(e["link"]) or not 100 <= e["link"] <= 32767: raise Bad("%s: only link kinds 100 and up" % w)
    if e["direction"] not in ("out", "in"): raise Bad("%s: direction is out or in" % w)
    _s(e["kind"], KIND, w + " kind")
    if "where" in e:
        if not isinstance(e["where"], dict) or not 1 <= len(e["where"]) <= 8: raise Bad("%s: where is an object of 1 to 8 fields" % w)
        for k, v in e["where"].items():
            _s(k, FIELD, w + " where field")
            if is_copy(v): raise Bad("%s: a where value is a literal" % w)
    if "items" in e and (not is_int(e["items"]) or e["items"] < 1):   # 2 Dec 2026, back-compatible: 1 is the one item a step always had;
        raise Bad("%s: items is a whole number, at least 1" % w)            # its top is the Limits record's fanout_items (within)


def _targets(x, what):
    """write_fact.on and set_field.on: one target, or each node linked to one (each_linked)"""
    if isinstance(x, dict) and "each_linked" in x: return _each_linked(x, what)
    _target(x, what)


def _leaf(x, what, ops=OPS):
    _keys(x, ("path", "op"), ("path", "op", "value"), what)
    _s(x["path"], PATH, what + " path")
    if x["op"] not in ops: raise Bad("%s: unknown comparison %r" % (what, x["op"]))
    if x["op"] in NOVALUE:
        if "value" in x: raise Bad("%s: %s takes no value" % (what, x["op"]))
    elif "value" not in x: raise Bad("%s: %s needs a value" % (what, x["op"]))
    elif is_copy(x["value"]): raise Bad("%s: a comparison's value is a literal" % what)
    elif x["op"] in WITHIN and not (is_int(x["value"]) and 1 <= x["value"] <= 31622400):
        raise Bad("%s: %s is whole seconds, 1 to 31622400" % (what, x["op"]))


WHEN_NODES = 1024   # the cost guard on a whole when (always on, as an op tree's 64): every op tree in it, at most this many nodes together


def when_nodes(when, cap=WHEN_NODES):
    """the op-tree nodes in a when, all levels, counted up to cap + 1"""
    n, todo = 0, [when]
    while todo and n <= cap:
        w = todo.pop()
        for i in next(iter(w.values())) if isinstance(w, dict) and len(w) == 1 and isinstance(next(iter(w.values())), list) else ():
            if isinstance(i, dict) and ("all" in i or "any" in i): todo.append(i)
            elif automations_ops.is_op(i): n += automations_ops.size(i, cap - n)
    return n


MAX_CONDITIONS = 16   # the most conditions one all/any list holds; the one place this number lives (pkg.load reads it: core_max_conditions)


def _when(x, level, what, ops=OPS):
    if level <= 1 and isinstance(x, dict) and when_nodes(x) > WHEN_NODES: raise Bad("%s: its op trees have at most %d nodes together" % (what, WHEN_NODES))
    if not isinstance(x, dict) or len(x) != 1 or next(iter(x)) not in ("all", "any"): raise Bad("%s is {all: [...]} or {any: [...]}" % what)
    items = next(iter(x.values()))
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_CONDITIONS: raise Bad("%s holds 1 to %d conditions" % (what, MAX_CONDITIONS))
    for i in items:
        if isinstance(i, dict) and ("all" in i or "any" in i):
            if level >= 3: raise Bad("%s: a when is at most 3 levels deep" % what)
            _when(i, level + 1, what, ops)
        elif automations_ops.is_op(i):    # a condition that is an op tree (14 Dec 2026): the value's own op set; met when it is true
            if ops is not OPS: raise Bad("%s: an op tree is a when's condition, not find's where (predicate.v1)" % what)
            automations_ops.check(i, what, _value, PATH)
        else: _leaf(i, what, ops)


def when_paths(when):
    """every path a when reads, at any depth: a comparison's path, and each path an op-tree condition reads (a get's, a copied arg's)"""
    out = []
    for i in next(iter(when.values())) if when else ():
        if "all" in i or "any" in i: out += when_paths(i)
        elif automations_ops.is_op(i): out += _tree_paths(i)
        else: out.append(i["path"])
    return out


def _tree_paths(x, d=1):
    if automations_ops.is_op(x):
        if not isinstance(x["args"], list): return []
        if d > automations_ops.DEPTH: return ["?"]
        if x["op"] == "get": return [p for p in x["args"][:1] if isinstance(p, str)]
        return [p for a in x["args"] for p in _tree_paths(a, d + 1)]
    if is_copy(x) and isinstance(x["copy"], str): return [x["copy"]] + [b for b in x.get("by") or () if isinstance(b, str)]
    return []


def _paths_only(x, d=1):
    """an op tree whose value only the paths it reads decide: no clock (now_plus, {now}), no new id, no kept cursor or node"""
    if automations_ops.is_op(x):
        return d <= automations_ops.DEPTH and x["op"] != "now_plus" and isinstance(x["args"], list) and all(_paths_only(a, d + 1) for a in x["args"])
    if isinstance(x, dict): return is_copy(x) and x["copy"] not in ("cursor", "node")
    return True


def _step(x, what):
    if not isinstance(x, dict): raise Bad("%s is an object" % what)
    a = x.get("action")
    if a == "write_fact": automations_steps.write_fact(x, what)
    elif a == "require" and "fact" in x: automations_steps.require_fact(x, what)
    elif a == "require": automations_steps.require(x, what)
    elif a == "set_field": automations_steps.set_field(x, what)
    elif a == "create": automations_steps.create(x, what)
    elif a in ("link", "unlink"): automations_steps.link(x, what)
    elif a in ("end", "unend"): automations_steps.end(x, what)
    elif a == "grant": automations_steps.give(x, what)
    elif a == "tally": automations_steps.tally(x, what)
    elif a == "request": automations_steps.request(x, what)
    elif a == "map": automations_steps.hook(x, what)
    elif a == "fetch_url": automations_steps.fetch(x, what)
    elif a == "keep_file_from": automations_steps.keep_file_from(x, what)
    elif a in ("check_states", "project"): automations_steps.check_states(x, what)
    elif a == "snapshot": automations_steps.snapshot(x, what)
    elif a in ("put_copies", "verify"): automations_steps.put_copies(x, what)
    elif a == "reduce": automations_reduce.check(x, what)
    else: raise Bad("%s: no such action %r" % (what, a))


reduce_of = automations_reduce.reduce_of   # worker.reduce reads it as automations.reduce_of


KEEP_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif", "image/x-icon", "application/pdf", "text/plain")   # fetch.KEEP_TYPES
KEPT_BY_STEP = ("content", "encoding", "content_type")


def _https_loc(v, what):
    """an https location: a literal, or copied (checked again, with the guard, when the step runs)"""
    if is_copy(v): _copy(v, what); return
    if not isinstance(v, str) or not v.startswith("https://") or len(v) > 2000 or any(c.isspace() for c in v): raise Bad("%s: an https location of at most 2000, or a copy" % what)


def _list(x, what):
    """a list held in one field of one node: {of: target, field}"""
    _keys(x, ("of", "field"), ("of", "field"), what); _target(x["of"], what + " of"); _s(x["field"], FIELD, what + " field")


GUARDED = ("write_fact", "set_field", "link", "end", "unend")   # the steps an on_fail {when, step} may carry: none a check above reads


def is_sealed(b):
    """the automation has a snapshot or put_copies step: then every step it has (steps and on_fail) is snapshot, put_copies or
    verify (the contract), and it runs as a self-held identity (worker.sealed)"""
    return any(isinstance(st, dict) and st.get("action") in SEALED_STEPS for k in ("steps", "on_fail") for st in (b.get(k) or []))


def _trigger(t):
    if not isinstance(t, dict): raise Bad("trigger is an object")
    if "every" in t: return automations_check.trigger_every(t)
    on = t.get("on")
    allowed = {"create": ("on", "kind"), "change": ("on", "kind", "field"), "fact": ("on", "kind", "fact_kind"),
               "end": ("on", "kind"), "unlink": ("on", "kind", "link")}.get(on)
    if not allowed: raise Bad("trigger on is create, change, fact, end or unlink, or the trigger is {every}")
    allowed = allowed + ("grant",)    # 9 Dec 2026: also on the records of a person whose Grant on this connection names run_as
    if "grant" in t:
        _s(t["grant"], NAME, "trigger grant (a connection name)")
        if on == "fact" and t.get("fact_kind") == "hook": raise Bad("a hook trigger has no grant: the hook names its own person")
    if "link" in t and (not is_int(t["link"]) or not 1 <= t["link"] <= 32767): raise Bad("trigger link is a link kind number")
    _keys(t, ("on", "kind") + (("fact_kind",) if on == "fact" else ()), allowed, "trigger")
    _s(t["kind"], KIND, "trigger kind")
    if "field" in t: _s(t["field"], FIELD, "trigger field")
    if "fact_kind" in t: _s(t["fact_kind"], FIELD, "trigger fact_kind")


def _for_each(f):
    """{kind, when?, due?, space?}: each slot, the steps run once per node of `kind` in the automation's scope that run_as may see
    (or, with `space` (2 Dec 2026, the list read every 6 hours), per node of `kind` that Group has change on, which includes every
    node keyed in its key space, core/sql/37-space-keys.sql; run_as must be a member of that Group),
    whose record meets `when` (the same grammar as the automation's own when, over ctx.record), and, with `due`
    {field, lead}, whose record.field (a time) is at most `lead` seconds away (or already past). The run's ctx.node is that
    node, so steps copy from record.* as on a create or change trigger.
    Or, with `grant` (12 Dec 2026, a connection name, not with `space`): per node of `kind` among the records of each person whose
    live Grant on that connection names run_as, found as a grant trigger finds them (worker.grant_owner: the Person node itself, or
    a node `in` one of their own collections), so a schedule and a grant trigger reach the same records on the same consent."""
    if not isinstance(f, dict): raise Bad("for_each is an object")
    _keys(f, ("kind",), ("kind", "when", "due", "space", "grant"), "for_each")
    if "space" in f and "grant" in f: raise Bad("for_each names a space or a grant, not both")
    if "grant" in f: _s(f["grant"], NAME, "for_each grant (a connection name)")
    if "space" in f and not (isinstance(f["space"], str) and (UUID.match(f["space"]) or SEED.match(f["space"]))): raise Bad("for_each space is a Group's node id or a @seed: key")
    _s(f["kind"], KIND, "for_each kind")
    if "when" in f: _when(f["when"], 0, "for_each when")
    if "due" in f:
        d = f["due"]
        if not isinstance(d, dict): raise Bad("for_each due is an object")
        _keys(d, ("field", "lead"), ("field", "lead"), "for_each due")
        _s(d["field"], FIELD, "for_each due field")
        ld = d["lead"]
        if isinstance(ld, dict):    # 2 Dec 2026: the lead read from a field of a node (the record, or one it names), else default
            _keys(ld, ("on", "field", "default"), ("on", "field", "default"), "for_each due lead")
            _target(ld["on"], "for_each due lead on"); _s(ld["field"], FIELD, "for_each due lead field")
            if not is_int(ld["default"]) or ld["default"] < 0: raise Bad("for_each due lead default is a whole number of seconds, at least 0 (its top: the Limits record)")
        elif not is_int(ld) or ld < 0:
            raise Bad("for_each due lead is a whole number of seconds, at least 0 (its top: the Limits record), or {on, field, default}")


def lead_default(d):
    """a due's lead when nothing is read: the literal lead, or {on, field, default}'s default"""
    return d["lead"]["default"] if isinstance(d["lead"], dict) else d["lead"]


def lead_read(d, v, top):
    """a {on, field, default} lead from the value v read in that field: a whole number of seconds >= 0, at most top; else default"""
    w = whole(v)
    return lead_default(d) if w is None or w < 0 else min(w, top)


def due(f, record, clock=None, lead=None):
    """for_each's due over one record: no due is true; a due field that is not a time does not. lead: the seconds the worker read
    for a {on, field, default} lead (lead_read); none: the literal lead or the default"""
    d = f.get("due")
    if not d: return True
    t = epoch(record.get(d["field"]))
    return t is not None and t - (lead_default(d) if lead is None else lead) <= (clock or now)()


def _run(x):
    _keys(x, ("kind", "state", "at", "rev"), ("kind", "state", "reason", "step", "at", "item", "items", "rev", "started", "ended", "ok", "writes", "wrote", "error", "retry"), "run")
    if x["kind"] != "run" or x["state"] not in ("done", "refused", "failed"): raise Bad("run kind/state")
    if x["state"] != "done" and not isinstance(x.get("reason"), str): raise Bad("a refused or failed run carries its reason")
    automations_check.run_items(x)
    _s(x["at"], TIME, "at")
    if "item" in x: _s(x["item"], UUID, "item")
    if not is_int(x["rev"]) or x["rev"] < 1: raise Bad("rev")
    for k in ("started", "ended"):
        if k in x: _s(x[k], TIME, k)
    automations_check.run_tail(x)


def _cause(x):
    _keys(x, ("automation", "rev", "item", "depth"), ("automation", "rev", "item", "event", "depth", "chain"), "cause")
    _s(x["automation"], UUID, "automation"); _s(x["item"], UUID, "item")
    if not is_int(x["depth"]) or x["depth"] < 1: raise Bad("cause depth is a whole number, at least 1 (no top: a chain stops on a loop or on its starter's cap a minute)")
    if "chain" in x: _chain(x["chain"])


CHAIN_ID = re.compile(r"^[A-Za-z0-9:/_.-]{1,200}$")
FP = re.compile(r"^[0-9a-f]{16}$")


def _chain(c):
    """cause.chain {id, by, seen}: the chain a write belongs to (id: the outside event that started it; by: whose cap a minute it counts on)
    and the fingerprints of the writes made in it so far (worker.fingerprint), so the same automation writing the same value on the same
    node again in one chain is seen as a loop"""
    _keys(c, ("id", "by", "seen"), ("id", "by", "seen"), "chain")
    _s(c["id"], CHAIN_ID, "chain id"); _s(c["by"], UUID, "chain by")
    if not isinstance(c["seen"], list) or not all(isinstance(f, str) and FP.match(f) for f in c["seen"]): raise Bad("chain seen is a list of fingerprints")


def _answer_fact(x):
    _keys(x, ("kind", "request_id", "connection", "call", "status"), ("kind", "request_id", "connection", "call", "status", "reason", "written", "skipped_older"), "answer")
    if x["kind"] != "answer" or x["status"] not in ("ok", "refused", "failed"): raise Bad("answer kind/status")


def _copies(x, root):
    """x carries a {copy: path} whose path starts at root"""
    if isinstance(x, dict):
        if is_copy(x) and isinstance(x["copy"], str) and x["copy"].split(".")[0] == root: return True
        if is_multiplied(x) and isinstance(x.get("by"), list) and any(isinstance(b, str) and b.split(".")[0] == root for b in x["by"]): return True
        if automations_ops.is_op(x) and any(p.split(".")[0] in (root, "?") for p in automations_ops.paths(x)): return True   # a get is a copy
        return any(_copies(v, root) for v in x.values())
    return isinstance(x, list) and any(_copies(v, root) for v in x)


def _automation(b):
    _keys(b, ("kind", "name", "run_as", "scope", "trigger", "steps"), ("kind", "name", "run_as", "scope", "trigger", "when", "steps", "on_fail", "needs"), "automation")
    if b["kind"] != "Automation": raise Bad("kind is Automation")
    if not isinstance(b["name"], str) or not 1 <= len(b["name"]) <= 120: raise Bad("name is 1 to 120 characters")
    _s(b["run_as"], UUID, "run_as")
    automations_check.aut_scope(b)
    _trigger(b["trigger"])
    if "when" in b: _when(b["when"], 1, "when")
    for k in ("steps", "on_fail"):
        if k in b: automations_check.aut_steps(b, k)
    if "needs" in b: automations_check.aut_needs(b["needs"])
    automations_check.aut_period(b)
    for k in ("steps", "on_fail"):                        # each_linked.items (2 Dec 2026): a step that goes on runs alone, from its cursor
        for st, el in fanned(b, k):
            if el.get("items", 1) != 1: automations_check.aut_items(b, k, st)
    if is_sealed(b) and not all(st.get("action") in SEALED_ONLY for k in ("steps", "on_fail") for st in (b.get(k) or [])):
        raise Bad("an automation with a snapshot or put_copies step has only snapshot, put_copies and verify steps (a sealed automation does nothing else)")
    automations_check.aut_origin(b)


def maps(b):
    """the automation has a map step (steps or on_fail)"""
    return any(isinstance(st, dict) and st.get("action") == "map" for k in ("steps", "on_fail") for st in (b.get(k) or []))


def grants(b):
    """the automation has a grant step (steps or on_fail): rule 24"""
    return any(isinstance(st, dict) and st.get("action") == "grant" for k in ("steps", "on_fail") for st in (b.get(k) or []))


def grants_to(b):
    """cal.2: the copied paths every grant step names as its Person (a set; exactly {fact.fields.person} on a mapped fact)"""
    return {str((st.get("to") or {}).get("account_group", {}).get("copy")) for k in ("steps", "on_fail") for st in (b.get(k) or [])
            if isinstance(st, dict) and st.get("action") == "grant" and isinstance((st.get("to") or {}).get("account_group"), dict)}


MAPPED_PERSON = "fact.fields.person"   # R23 (30 Nov 2026): the Person a per_person row carries, written by the worker, never the answer


def own_person_slot(b):
    """R23 (12 Dec 2026: the own-Person exception, no looser): a schedule {every, for_each {kind: Person, grant: C}} whose every
    create with a copied `of` in its `in` copies exactly the slot's own Person ({copy: node}) and names that same connection C as
    its `grant`. The worker checks it again when the step runs (Worker.own_slot): that Person is ctx.trigger.person, which run()
    sets only after grant_owner found them again with their Grant on C good"""
    t = b.get("trigger") if isinstance(b.get("trigger"), dict) else {}
    fe = t.get("for_each") if isinstance(t.get("for_each"), dict) else {}
    if "every" not in t or fe.get("kind") != "Person" or not isinstance(fe.get("grant"), str): return False
    ins = copied_ins(b)
    return bool(ins) and all(x["of"] == {"copy": "node"} and x["grant"] == fe["grant"] for x in ins)


def copied_ins(b):
    """the `in` of every create (steps or on_fail) whose `in` is an account with a copied `of` (R23)"""
    return [st["in"] for k in ("steps", "on_fail") for st in (b.get(k) or [])
            if isinstance(st, dict) and st.get("action") == "create" and is_account(st.get("in")) and is_copy(st["in"].get("of"))]


def copied_of(b, only=None):
    """the automation has a create (steps or on_fail) whose `in` has a copied `of` (R23); only: and every such copy
    is exactly that path"""
    ofs = [x["of"] for x in copied_ins(b)]
    if only is not None: return bool(ofs) and all(o == {"copy": only} for o in ofs)
    return bool(ofs)


def _mapping(m):
    _keys(m, ("kind", "key", "node", "fields"), ("kind", "name", "each", "key", "cursor", "node", "fields", "as", "max_items", "next", "per_person", "carry", "links", "write", "rules", "nodes"), "mapping")
    if "per_person" in m and m["per_person"] is not True: raise Bad("per_person is true or absent")
    if m.get("per_person") and ({"person", "on"} & set(m["fields"])): raise Bad("a per_person mapping's fields person and on are the worker's own")
    if "carry" in m: automations_mapping.mp_carry(m)
    if m["kind"] != "Mapping": raise Bad("kind is Mapping")
    if "each" in m: _s(m["each"], MEACH, "each")
    _s(m["key"], MPATH, "key")
    if "cursor" in m: _s(m["cursor"], MPATH, "cursor")
    n = m["node"]; automations_mapping.mp_node(n)
    f = m["fields"]; automations_mapping.mp_fields(f)
    if "write" in m and m["write"] not in WRITES: raise Bad("write is facts or fields")
    if "rules" in m: automations_mapping.mp_guards(m, f, n)
    automations_mapping.mp_as(m)
    if "max_items" in m and not (is_int(m["max_items"]) and m["max_items"] >= 1): raise Bad("max_items is a whole number, at least 1 (its top: the Limits record)")
    if "next" in m: automations_mapping.mp_next(m)
    if "nodes" in m: automations_mapping.mp_nodes(m)


def _links(x):
    """2 Dec 2026: the links a mapping knows, in its own data: {host, path, word, sub?}. A link is a https link whose host is host (or,
    with sub, any host under it) and whose path starts with path; word names it. No pattern language: a host, a path prefix, a word."""
    if not isinstance(x, list) or not 1 <= len(x) <= 32: raise Bad("links is 1 to 32 entries")
    for e in x:
        _keys(e, ("host", "path", "word"), ("host", "path", "word", "sub"), "links entry")
        if not (isinstance(e["host"], str) and LINK_HOST.fullmatch(e["host"])): raise Bad("links host is a lower-case host name")
        if not (isinstance(e["path"], str) and LINK_PATH.fullmatch(e["path"])): raise Bad("links path starts with / (at most 100)")
        _s(e["word"], FIELD, "links word")
        if "sub" in e and not isinstance(e["sub"], bool): raise Bad("links sub is true or false")


def _mapped(x):
    _keys(x, ("kind", "mapping", "request_id", "fields"), ("kind", "mapping", "request_id", "fields", "skipped"), "mapped")
    for v in x["fields"].values():
        if not isinstance(v, (str, int, float, bool)): raise Bad("mapped values are scalars")


def _cursor_fact(x):
    _keys(x, ("kind", "mapping", "request_id", "value"), ("kind", "mapping", "request_id", "value", "item", "node"), "cursor")
    if "item" in x and not (isinstance(x["item"], str) and UUID.match(x["item"])): raise Bad("cursor item is a work item's id")
    if "node" in x and not (isinstance(x["node"], str) and UUID.match(x["node"])): raise Bad("cursor node is the for_each node's id (next.resume)")
    if x["kind"] != ("cursor:%s:%s" % (x.get("node"), x.get("mapping")) if "node" in x else "cursor"):
        raise Bad("cursor kind is cursor, or cursor:<node>:<mapping> with node (next.resume)")


def _bargs(a):
    if not isinstance(a, dict) or len(a) > 32: raise Bad("args")
    for k, v in a.items():
        _s(k, ARG, "argument")
        if NOCOOKIE.search(k): raise Bad("no cookie or session argument (P107)")
        sc = lambda y: y is None or isinstance(y, (str, int, float, bool))
        if not (sc(v) or (isinstance(v, list) and len(v) <= 64 and all(sc(y) for y in v))): raise Bad("argument %s is a scalar or a list of scalars" % k)


def _request(r):
    _keys(r, ("v", "request_id", "connection", "call", "args", "as", "sent_at"),
          ("v", "request_id", "connection", "call", "args", "as", "grant", "run_as", "cause", "relay", "sent_at"), "request")
    if r["v"] != 1: raise Bad("v is 1")
    _s(r["request_id"], UUID, "request_id"); _s(r["connection"], NAME, "connection"); _s(r["call"], CALL, "call")
    if NOSEND.search(r["call"]): raise Bad("no call named send")
    _bargs(r["args"])
    if r["as"] is not None:
        _s(r["as"], UUID, "as")
        if "grant" not in r: raise Bad("a request for a person carries its grant")
    if "grant" in r: _s(r["grant"], UUID, "grant")
    if ("run_as" in r) != ("cause" in r): raise Bad("run_as and cause come together")
    if "run_as" in r: _s(r["run_as"], UUID, "run_as"); _cause(r["cause"])
    elif r["as"] is None: raise Bad("a request with no automation is the connections door's, for a person")
    if "relay" in r and (r["relay"] is not True or "run_as" in r or r["as"] is None): raise Bad("relay is true, for a person, never with run_as")
    _s(r["sent_at"], TIME, "sent_at")


def _stream(s):
    """broker.v1 stream: a closed object; v 1; stream_id, as and grant are uuids; connection and call are names;
    args as a request's; after, when present, a whole number >= 0; sent_at a time"""
    _keys(s, ("v", "stream_id", "connection", "call", "args", "as", "grant", "sent_at"),
          ("v", "stream_id", "connection", "call", "args", "as", "grant", "after", "sent_at"), "stream")
    if s["v"] != 1: raise Bad("v is 1")
    _s(s["stream_id"], UUID, "stream_id"); _s(s["connection"], NAME, "connection"); _s(s["call"], CALL, "call")
    if NOSEND.search(s["call"]): raise Bad("no call named send")
    _bargs(s["args"]); _s(s["as"], UUID, "as"); _s(s["grant"], UUID, "grant")
    if "after" in s and not (is_int(s["after"]) and s["after"] >= 0): raise Bad("after is a whole number >= 0")
    _s(s["sent_at"], TIME, "sent_at")


def _bytes(s):
    """a bytes call: a closed object; v 1; bytes_id, as and grant are uuids; connection and call are names; args as a request's;
    range, when present, one byte range; sent_at a time"""
    _keys(s, ("v", "bytes_id", "connection", "call", "args", "as", "grant", "sent_at"),
          ("v", "bytes_id", "connection", "call", "args", "as", "grant", "range", "sent_at"), "bytes")
    if s["v"] != 1: raise Bad("v is 1")
    _s(s["bytes_id"], UUID, "bytes_id"); _s(s["connection"], NAME, "connection"); _s(s["call"], CALL, "call")
    if NOSEND.search(s["call"]): raise Bad("no call named send")
    _bargs(s["args"]); _s(s["as"], UUID, "as"); _s(s["grant"], UUID, "grant")
    if "range" in s: _s(s["range"], BYTE_RANGE, "range")
    _s(s["sent_at"], TIME, "sent_at")


BYTE_RANGE = re.compile(r"^bytes=[0-9]{1,12}-([0-9]{1,12})?$")


def _answer(a):
    _keys(a, ("v", "request_id", "status"), ("v", "request_id", "status", "answer", "reason", "retry_after"), "answer")
    if a["v"] != 1: raise Bad("v is 1")
    _s(a["request_id"], UUID, "request_id")
    if a["status"] == "ok":
        if "answer" not in a or "reason" in a: raise Bad("ok carries the answer and no reason")
    elif a["status"] in ("refused", "failed"):
        if "reason" not in a or "answer" in a: raise Bad("%s carries a reason and no answer" % a["status"])
    else: raise Bad("status is ok, refused or failed")
    if "retry_after" in a and not (is_int(a["retry_after"]) and 1 <= a["retry_after"] <= 3600): raise Bad("retry_after")


def _grant(g):
    _keys(g, ("kind", "connection", "person", "automation", "expires"), ("kind", "connection", "person", "automation", "expires", "calls"), "grant")
    if g["kind"] != "Grant": raise Bad("kind is Grant")
    _s(g["connection"], NAME, "connection"); _s(g["person"], UUID, "person"); _s(g["automation"], UUID, "automation")
    _s(g["expires"], TIME, "expires")
    if "calls" in g:
        if not isinstance(g["calls"], list) or not 1 <= len(g["calls"]) <= 32 or len(set(map(str, g["calls"]))) != len(g["calls"]): raise Bad("calls holds 1 to 32 distinct calls")
        for c in g["calls"]:
            _s(c, CALL, "call")
            if NOSEND.search(c): raise Bad("no call named send")


def _grant_state(g):
    _keys(g, ("kind", "state", "at"), ("kind", "state", "at", "reason"), "grant_state")
    if g["kind"] != "grant" or g["state"] not in ("active", "expired", "revoked"): raise Bad("grant state")


def _event(e):
    _keys(e, ("kind", "connection", "event_id", "body"), ("kind", "connection", "event_id", "body"), "event")
    if e["kind"] != "hook" or not isinstance(e["body"], dict): raise Bad("event")


CHECKS = {"automation.schema.json#": _automation, "automation.schema.json#/$defs/run": _run, "automation.schema.json#/$defs/cause": _cause,
          "automation.schema.json#/$defs/answer": _answer_fact, "mapping.schema.json#": _mapping, "mapping.schema.json#/$defs/mapped": _mapped,
          "mapping.schema.json#/$defs/cursor_fact": _cursor_fact, "broker.schema.json#/$defs/request": _request,
          "broker.schema.json#/$defs/answer": _answer, "broker.schema.json#/$defs/event": _event, "broker.schema.json#/$defs/grant": _grant,
          "broker.schema.json#/$defs/grant_state": _grant_state, "broker.schema.json#/$defs/stream": _stream,
          "broker.schema.json#/$defs/bytes": _bytes}
# broker.v1 connection declarations live in the broker and are never read by the core: shared/checks/gates/contractgoldens checks their goldens


def check(ref, x):
    """None when x fits the contract item ref (a golden's `schema`), else why"""
    try: CHECKS[ref](x); return None
    except Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e


def check_automation(b): return check("automation.schema.json#", b)


def check_where(w):
    """None when w is a predicate.v1 condition over record paths only (find), else why: _when with the one root `record` and FIND_OPS"""
    def paths(x): return [p for i in next(iter(x.values())) for p in (paths(i) if "all" in i or "any" in i else [i["path"]])]
    try:
        _when(w, 1, "where", FIND_OPS)
        p = next((p for p in paths(w) if not p.startswith("record.")), None)
        if p: raise Bad("where reads record paths only: %r" % p)
        def lits(x): return [v for i in next(iter(x.values())) for v in (lits(i) if "all" in i or "any" in i else [i["value"]] if "value" in i else [])]
        for v in lits(w): _literal(v)
        return None
    except Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e


def _finite(v): return v == v and v not in (float("inf"), float("-inf"))


def _digits(t):
    """a JSON number's text as (negative, digits, exponent) with no leading or trailing zero digit, so two texts of one value give one
    triple (0 and -0 both give (False, "", 0))"""
    t = t.lower(); neg = t.startswith("-"); m, _, e = t.lstrip("+-").partition("e"); i, _, f = m.partition(".")
    d = (i + f).lstrip("0"); x = int(e or 0) - len(f)
    if not d: return (False, "", 0)
    return (neg, d.rstrip("0"), x + len(d) - len(d.rstrip("0")))


def exact_number(s):
    """a where's number as find reads it (json.loads' parse_float and parse_int): one a double keeps unchanged, else ValueError. 1e400 and
    1e-400 leave the double's range, 1.00000000000000001 and 9007199254740993 lose digits: SQL and Python would read them apart"""
    v = float(s)
    if not _finite(v) or _digits(repr(v)) != _digits(s): raise ValueError("the number %s is not kept unchanged by a double" % s)
    return int(s) if s.lstrip("-").isdigit() else v


def _literal(v, depth=0):
    """a where's value as SQL reads it: every number finite (a float that json.loads made inf or nan, from 1e400, NaN or Infinity, does
    not round-trip as a JSON number), every RFC 3339 time with at most 6 fraction digits; at any depth"""
    if depth > 64: raise Bad("where: a value is at most 64 levels deep")
    if isinstance(v, float) and not _finite(v): raise Bad("where: a number is finite (no NaN, Infinity or 1e400)")
    if isinstance(v, str) and LONG_FRAC.match(v): raise Bad("where: a time has at most 6 fraction digits")
    for y in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()): _literal(y, depth + 1)


def check_chain(c):
    """None when c is a cause's chain {id, by, seen}, else why"""
    try: _chain(c); return None
    except Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e
def check_mapping(m): return check("mapping.schema.json#", m)
def check_request(r): return check("broker.schema.json#/$defs/request", r)
def check_answer(a): return check("broker.schema.json#/$defs/answer", a)
def check_stream(s): return check("broker.schema.json#/$defs/stream", s)
def check_bytes(s): return check("broker.schema.json#/$defs/bytes", s)


# ---- reading values: copies, never computed ------------------------------------------------------------------------------
MISSING = object()


def bind_new(st, ns, item, i):
    """a step with every {new: "uuid"} replaced by a uuid5 of (the work item, the step index i, the value's own path in the step, e.g.
    args.channel_id); a {new, name} by a uuid5 of (the item, the name), so one id is the same in every step of the item that names it.
    The item and the step are the same on a retry, so a retry reuses the id and writes nothing twice. A step with none is returned as it is."""
    import uuid
    def go(x, path):
        if is_new(x) and set(x) <= {"new", "name"} and x.get("new") == "uuid":
            seed = "%s/new/%s" % (item, x["name"]) if "name" in x else "%s/%d/new/%s" % (item, i, path)
            return str(uuid.uuid5(ns, seed))
        if isinstance(x, dict): return {k: go(v, path + "." + k if path else k) for k, v in x.items()}
        if isinstance(x, list): return [go(v, "%s.%d" % (path, n)) for n, v in enumerate(x)]
        return x
    return go(st, "")


def each_items(answer, each):
    """the list a mapping's `each` names: the path before [*], or the answer itself for a bare [*] (its root is the array)"""
    head = each[:-3]
    return answer if head == "" else walk(answer, head)


def walk(obj, dotted):
    for seg in dotted.split("."):
        if not isinstance(obj, dict) or seg not in obj: return MISSING
        obj = obj[seg]
    return obj


def at_path(path, ctx):
    root, _, rest = path.partition(".")
    return walk(ctx.get(root), rest) if ctx.get(root) is not None else MISSING


def whole(x):
    """a whole number from a JSON integer or a string of decimal digits (an optional leading minus), else None"""
    if is_int(x): return x
    if isinstance(x, str) and re.fullmatch(r"-?[0-9]{1,18}", x): return int(x)
    return None


def value(v, ctx, cursor=MISSING):
    """(ok, value): a literal as it is; {"copy": path} copied (ok False when absent); {"copy": "cursor"} the kept cursor;
    {"copy": path, "times": 10^k} the whole number there times 10^k (ok False when absent or not a whole number);
    {"copy": path, "by": [paths], "times"?, "per"?} the whole numbers there multiplied, times 10^k, floor-divided by per;
    {"op": name, "args": [values]} an op tree (automations_ops), its args read by this same function, a get as a copy"""
    if automations_ops.is_op(v): return automations_ops.run(v, lambda a: value(a, ctx, cursor), lambda p: at_path(p, ctx), clock_of(ctx))
    if v == {"copy": "cursor"}: return (cursor is not MISSING, None if cursor is MISSING else cursor)
    if is_times(v): return automations_mapping.value_times(v, ctx)
    if is_multiplied(v): return automations_mapping.value_multiplied(v, ctx)
    if v == {"copy": "node"}: return (bool(ctx.get("node")), ctx.get("node"))
    if is_now(v) and v.get("now") == "time" and set(v) <= set(NOW_KEYS): return automations_mapping.value_now(v, ctx)
    if is_as(v): return automations_mapping.value_as(v, ctx)
    if is_copy(v):
        x = at_path(v["copy"], ctx)
        return (x is not MISSING, None if x is MISSING else x)
    return True, v


def key_value(k, ctx):
    """(ok, key) for a create's, a map step's or a snapshot's own key: a copy or an op tree is read, anything else is the literal it is.
    The checker takes only a literal or a copy there; an op tree that reached a key anyway is still evaluated, never used as an object"""
    if is_period(k): return period_key(k, ctx)      # 19 Dec 2026: the slot's start, from the work item, not the clock
    return value(k, ctx) if is_copy(k) or automations_ops.is_op(k) else (True, k)


def fingerprint_value(v, ctx):
    """what a chain fingerprint compares for an op tree that reads the clock: the tree computed on a fixed clock (1970), so its data
    part still counts (a changed copy is a new write) and the time it was run does not"""
    epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
    def leaf(a):                  # a {now} arg reads the same fixed clock
        if not is_now(a): return value(a, ctx)
        if now_time(a) is None: return (False, None)
        t = epoch + datetime.timedelta(days=a.get("plus_days", 0), minutes=a.get("plus_minutes", 0))
        return True, t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return automations_ops.run(v, leaf, lambda p: at_path(p, ctx), epoch)


def _num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)


def _same(a, b):
    """JSON equality as SQL's jsonb = has it, at any depth: numbers by value (1 is 1.0), true is never 1, false never 0, null only null"""
    if _num(a) or _num(b): return _num(a) and _num(b) and a == b
    if isinstance(a, list) and isinstance(b, list): return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=False))
    if isinstance(a, dict) and isinstance(b, dict): return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _cmp(op, a, b):
    num = _num
    same = (num(a) and num(b)) or (type(a) is type(b))
    if op == "eq": return _same(a, b)
    if op == "ne": return not _same(a, b)
    if op in ("lt", "le", "gt", "ge"):
        if not (same and (num(a) or isinstance(a, str))): return False
        return {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]
    if op == "in": return isinstance(b, list) and any(_same(a, y) for y in b)
    if op == "contains":
        if isinstance(a, list): return any(_same(y, b) for y in a)
        return isinstance(a, str) and isinstance(b, str) and b in a
    if op == "starts_with": return isinstance(a, str) and isinstance(b, str) and a.startswith(b)
    return False


def epoch(x):
    """a time as Unix seconds (float): whole Unix seconds as they are, or an RFC 3339 time with a zone; else None"""
    if is_int(x): return float(x)
    if isinstance(x, str) and LONG_FRAC.match(x): return None   # more than 6 fraction digits is no time (predicate.v1), as core_epoch reads it
    t = _time(x) if isinstance(x, str) else None
    return t.timestamp() if t else None


def now(): return datetime.datetime.now(datetime.timezone.utc).timestamp()


def holds(when, ctx, clock=None):
    """a `when` (automation.v1) against ctx {record, prev, fact}; mismatched types compare false; absent when holds. An op-tree
    condition {op, args} is met when its value is true: false, absent or anything else is not.
    past / future compare a time with the clock (clock(): Unix seconds; by default the run's own clock, else this process's); not a time:
    false. The clock is read once per evaluation: every comparison, every {now} and every op tree's now_plus in the when count from
    that same time"""
    if not when: return True
    if when_nodes(when) > WHEN_NODES: return False      # the whole-when guard, at run time too (a Tool's when is read on tools/list)
    t = clock() if clock else clock_of(ctx).timestamp()
    return _met(when, dict(ctx, _clock=t), t)


def _met(when, ctx, t):
    clock = lambda: t
    (j, items), = when.items()
    res = []
    for i in items:
        if "all" in i or "any" in i: res.append(_met(i, ctx, t)); continue
        if automations_ops.is_op(i):      # an op tree: the value() path, so one evaluator; met only when its value is true
            ok, v = value(i, ctx)         # ctx carries t as its clock
            res.append(ok and v is True); continue
        x = at_path(i["path"], ctx)
        if i["op"] in ("past", "future"):
            e = None if x is MISSING else epoch(x)
            res.append(e is not None and (e <= clock() if i["op"] == "past" else e > clock())); continue
        if i["op"] in WITHIN:
            e = None if x is MISSING else epoch(x); c = clock(); s = i["value"]
            res.append(e is not None and (c - s <= e <= c if i["op"] == "past_within" else c < e <= c + s)); continue
        if i["op"] == "exists": res.append(x is not MISSING)
        elif i["op"] == "missing": res.append(x is MISSING)
        else: res.append(x is not MISSING and _cmp(i["op"], x, i["value"]))
    return all(res) if j == "all" else any(res)


def fact_only(when):
    """a when the trigger fact alone decides: every leaf reads a `fact.` path with a literal comparison, never past or future (they
    read the clock). An op-tree condition: every path it reads is a `fact.` one and nothing else decides it (_paths_only). A fact is
    never edited, so its answer is the same at the event and at the run, and the worker reads it before any work item exists (W1). An
    absent when: False (nothing to decide)."""
    if not when: return False
    (j, items), = when.items()
    return all(fact_only(i) if ("all" in i or "any" in i) else
               (_paths_only(i) and all(p.startswith("fact.") for p in _tree_paths(i))) if automations_ops.is_op(i) else
               (isinstance(i.get("path"), str) and i["path"].startswith("fact.") and i.get("op") not in ("past", "future"))
               for i in items)


# ---- mapping: an answer becomes facts ------------------------------------------------------------------------------------
def texts(x, out=None, depth=0):
    """the strings under a value, in order (a string itself; a list's or an object's values, depth first), at most LINK_SCAN[0]"""
    out = [] if out is None else out
    if len(out) >= LINK_SCAN[0] or depth > 8: return out
    if isinstance(x, str): out.append(x[:LINK_SCAN[1]])
    elif isinstance(x, list):
        for y in x: texts(y, out, depth + 1)
    elif isinstance(x, dict):
        for y in x.values(): texts(y, out, depth + 1)
    return out


def https_links(t):
    """the https links in a text, in order, as they are (a closing stop or bracket left out)"""
    return (m.group(0).rstrip(".,;:)]") for m in URL_IN_TEXT.finditer(t))


def first_link(x, links):
    """(link, word) of the first https link in the texts under x that one of links names (texts in order, links in a text by place,
    the first entry that names it), or None"""
    for t in texts(x):
        for u in https_links(t):
            host, _, rest = u[8:].partition("/")
            host = host.split(":")[0].lower(); path = "/" + rest
            for e in links or ():
                if (host == e["host"] or (e.get("sub") is True and host.endswith("." + e["host"]))) and path.startswith(e["path"]) and len(path) > len(e["path"]): return u, e["word"]
    return None


def convert(c, x, links=None):
    """(ok, value) by a converter of mapping.v1; ok False: present but does not convert. links: the mapping's own (link, link_word)"""
    if c is None: return (True, x) if isinstance(x, (str, int, float, bool)) and x is not None else (False, None)
    if c == "string": return automations_mapping.conv_string(x)
    if c == "int": return automations_mapping.conv_int(x)
    if c == "bool": return (True, x) if isinstance(x, bool) else (False, None)
    if c == "int_list": return automations_mapping.conv_int_list(x)
    if c == "url": return automations_mapping.conv_first_https(x)
    if c == "self_status": return automations_mapping.conv_self_status(x)
    if c in ("link", "link_word"):  # 2 Dec 2026: the first link the mapping's links name, anywhere in the texts under the path; or its word
        r = first_link(x, links)
        return (True, r[0] if c == "link" else r[1]) if r else (False, None)
    if c == "time": return automations_mapping.conv_time(x)
    return False, None


def held_of(m, answer):
    """how many items one piece carried"""
    lst = each_items(answer, m["each"]) if m.get("each") else MISSING
    return len(lst) if isinstance(lst, list) else 0


def more_of(m, answer):
    """next, the more, token and last forms: (another piece follows, how many items this piece carried). `more` is true only when the
    answer's root carries JSON true there. The cursor form: next_cursor"""
    n = held_of(m, answer)
    if "token" in m["next"] or "last" in m["next"]:            # cal.2: another piece follows when the answer names a non-empty token
        return next_token(m, answer) is not None, n
    return walk(answer, m["next"]["more"]) is True, n


def next_token(m, answer):
    """cal.2: the next piece's page token (token form of next), or None. 14 Dec 2026, last form: the last item's value at `last` (a
    non-empty text, or a whole number as text), while the piece carried items and, when `more` is named, the answer's root has there
    something other than null, false or "" (an outside `next` link, a has_more true): a keyset piece goes on from where the last ended"""
    if "last" in m["next"]:
        if "more" in m["next"] and walk(answer, m["next"]["more"]) in (MISSING, None, False, ""): return None
        return last_value(m, answer)
    t = walk(answer, m["next"]["token"])
    return t if isinstance(t, str) and 0 < len(t) <= 2048 else None


def next_cursor(m, answer, sent, what="cursor"):
    """next.cursor (or next.keep) over one piece sent with the cursor `sent` (None: the first): automations_mapping.next_value"""
    return automations_mapping.next_value(m["next"][what], answer, each_items(answer, m["each"]), sent)


def last_value(m, answer):
    """next.last: the piece's last item's value at `last` (a non-empty text, or a whole number as text), or None. With resume it
    is also the place kept at the end of the list (14 Dec 2026, a running cursor): the next slot goes on after it, not from the first"""
    lst = each_items(answer, m["each"]) if m.get("each") else MISSING
    if not isinstance(lst, list) or not lst: return None
    t = walk(lst[-1], m["next"]["last"]) if isinstance(lst[-1], dict) else MISSING
    if is_int(t): t = str(t)
    return t if isinstance(t, str) and 0 < len(t) <= 2048 else None


def apply_mapping(m, answer, default_items, clock=None):
    """-> (cursor or None, [(key text, fields, skipped)], how many items past max_items). Copies and converts only. default_items: the
    Limits record's mapping_items_default, for a mapping with no max_items"""
    return _apply(m, answer, default_items, False, clock)


def apply_fields(m, answer, default_items, clock=None):
    """write "fields" (12 Dec 2026): apply_mapping's items, with a null read as missing (not written, not skipped), and each item's
    rules `at` times -> (cursor or None, [(key text, fields, skipped, {field: the at time in UTC, or None when absent or no time})], over)"""
    return _apply(m, answer, default_items, True, clock)


def _apply(m, answer, default_items, fields_mode, clock):     # clock: the run's one clock (None: this process's own)
    cur = walk(answer, m["cursor"]) if m.get("cursor") else MISSING
    cursor = cur if isinstance(cur, str) and len(cur) <= 2048 else None
    if m.get("each"):
        lst = each_items(answer, m["each"])
        items = lst if isinstance(lst, list) else []
    else: items = [answer]
    cap = m.get("max_items", default_items); out = []
    for it in items[:cap]:
        k = walk(it, m["key"])
        if isinstance(k, bool) or not isinstance(k, (str, int)) or k == "": continue
        fields, skipped = automations_mapping.item_fields(m, it, fields_mode, clock)
        if m.get("nodes"):    # 19 Dec 2026, nodes: and each extra node's own fields, and the item itself (its about key reads it), not in fields
            out.append((str(k), fields, skipped, automations_mapping.item_ats(m, it) if fields_mode else {},
                        {"nodes": [automations_mapping.node_fields(e, it, clock) for e in m["nodes"]], "item": it})); continue
        if not fields_mode: out.append((str(k), fields, skipped)); continue
        out.append((str(k), fields, skipped, automations_mapping.item_ats(m, it)))
    return cursor, out, max(0, len(items) - cap)


# ---- tally: the one arithmetic action ----------------------------------------------------------------------------------------
# No logic of a domain lives here: the table is data on a node the operator wrote. This code only looks up which outcome the table
# gives each named input, uses a whole number of minutes (given, or a duration rounded UP to whole minutes, once), adds the whole
# per-minute factors that apply, and multiplies: minutes x factors, exactly (no division, no rounding).
# Table node body:
#   unit:    a plain name (a-z, 1..16): the answer's fields are named after it
#   factors: [{what, per_minute}]                                    whole numbers per minute, in the unit
#   choose:  {inputs: {<input name>: {<value>: "count" | "zero" | "none"}},
#                                   every input named here must be given, with a listed value; zero = total 0; none = nothing
#             uses:   [{factor: <a factors[].what>, when?: {<input name>: [values]}}]}
#            a variant: choose.<variant> is its own {inputs?, uses}, picked by the step's `variant`
# How many minutes: given (minutes), or end - start: each time cut to its whole ms (as a JavaScript Date keeps it), the
#   difference in ms rounded UP to whole minutes, once (28 Nov 2026); or a fractional count, microminutes (a whole number of
#   10^-6 minutes): the factors are per minute, so the total is microminutes x factors / 10^6, rounded half-up once, and needs
#   reconciliation unless microminutes x factors is whole in thousandths of the unit (28 Nov 2026).
# Answer (the fields the step writes on the target):
#   "tallied": minutes (or microminutes), <unit>_per_minute (the factors that applied, added), total_<unit>
#   "nothing": reason (an input whose value is none, or zero minutes), minutes 0, total_<unit> 0
#   "needs reconciliation": reason, total_<unit> 0 (an input missing or with an unlisted value; missing or conflicting times;
#   a table without the data or a factor it names)
TALLIED, NOTHING, RECON = "tallied", "nothing", "needs reconciliation"
OUTCOMES = ("count", "zero", "none")
UNIT = re.compile(r"^[a-z]{1,16}$")


def _time(v):
    if not isinstance(v, str) or not TIME.match(v): return None
    try: t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError: return None
    return t if t.tzinfo else None


EPOCH, MS = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc), datetime.timedelta(microseconds=1000)


def _scalar(v): return v if isinstance(v, (str, int, bool)) else None


def tally(table, start, end, inputs, only=None, variant=None, minutes=None, microminutes=None):
    """table: the table node's body; start, end: times (None = missing); inputs: {name: value} (absent = missing);
    only: these factor names alone may apply (one target per factor), or None for every use the table lists;
    variant: the name of a variant under table.choose (its own {inputs?, uses}), or None for table.choose itself;
    minutes: a whole number of minutes given in place of start and end (a count the source already made);
    microminutes: a whole number of 10^-6 minutes given in place of both (a fractional count, rounded half-up once)."""
    u = table.get("unit") if isinstance(table, dict) else None
    if not isinstance(u, str) or not UNIT.match(u): return {"state": RECON, "reason": "the table names no plain unit"}
    tot, per = "total_" + u, u + "_per_minute"
    recon = lambda why: {"state": RECON, "reason": why, tot: 0}
    r = automations_tally.tally_choose(table, variant)
    if not isinstance(r, dict): return recon("the table has no choose")
    named, uses = r.get("inputs", {}), r.get("uses")
    if not isinstance(named, dict) or not isinstance(uses, list) or not all(isinstance(x, dict) for x in named.values()):
        return recon("the table has no choose")
    got, bad = automations_tally.tally_got(named, inputs)
    if got is None: return recon("unknown %s" % bad[:64])
    nones = [k for k in sorted(got) if got[k] == "none"]
    qty = "microminutes" if microminutes is not None else "minutes"
    nothing = lambda why: {"state": NOTHING, "reason": why, qty: 0, tot: 0}
    m, ans = automations_tally.tally_count(minutes, microminutes, start, end, nones, inputs, recon, nothing)
    if ans is not None: return ans
    if nones: return nothing("%s %s" % (nones[0][:64], str(inputs.get(nones[0]))[:64]))
    if m == 0: return nothing("zero " + qty)
    out = {"state": TALLIED, qty: m}
    if "zero" in got.values(): return dict(out, **{per: 0, tot: 0})
    pm, ans = automations_tally.tally_pm(table, uses, inputs, only, recon)
    if ans is not None: return ans
    if m * pm > 2 ** 53: return recon("the total is over 2^53")      # review core-fg #3: never a total a JSON reader loses
    return automations_tally.tally_total(out, qty, m, pm, per, tot, recon)


# ---- the Limits record applied (limits.py reads it; no number is kept here) -------------------------------------------
RAISE = {"steps": "automation_steps", "on_fail": "automation_on_fail"}


def effective(b, lim, ceil):
    """the limits one automation runs under: the record's values, raised by the automation's own `needs` only where the record's
    ceilings allow. -> (values, None) or (None, why)"""
    out = dict(lim)
    for k, v in (b.get("needs") or {}).items():
        if k not in lim: return None, "needs.%s is not a name of the Limits record" % k
        top = (ceil or {}).get(k)
        if v > lim[k] and (top is None or v > top):
            return None, "needs.%s %d is above what the Limits record allows (%s)" % (k, v, "no raise" if top is None else top)
        out[k] = max(v, lim[k])
    return out, None


def _nows(x):
    """every {now, plus_days | plus_minutes} value under x"""
    if isinstance(x, dict):
        if is_now(x): yield x
        for y in x.values(): yield from _nows(y)
    elif isinstance(x, list):
        for y in x: yield from _nows(y)


def fanned(b, k="steps"):
    """the each_linked targets of an automation's steps (k: steps or on_fail; an on_fail {when, step} entry counts its step)"""
    for st in b.get(k) or []:
        st = st.get("step", st) if isinstance(st, dict) else st
        on = st.get("on") if isinstance(st, dict) else None
        if isinstance(on, dict) and isinstance(on.get("each_linked"), dict): yield st, on["each_linked"]


def within(b, lim, ceil):
    """None when the automation (already valid by check_automation) fits the Limits record, else why"""
    e, why = effective(b, lim, ceil)
    if why: return why
    for _, el in fanned(b):
        if el.get("items", 1) > e["fanout_items"]: return "each_linked items %d is above fanout_items %d" % (el["items"], e["fanout_items"])
    for k, name in RAISE.items():
        if len(b.get(k) or []) > e[name]: return "%s has %d steps, more than %s %d" % (k, len(b[k]), name, e[name])
    t = b["trigger"]
    if "every" in t and not lim["schedule_min_seconds"] <= t["every"] <= lim["schedule_max_seconds"]:
        return "every is %d seconds, outside %d to %d (the Limits record)" % (t["every"], lim["schedule_min_seconds"], lim["schedule_max_seconds"])
    d = (t.get("for_each") or {}).get("due")
    if d and lead_default(d) > e["due_lead_seconds"]: return "for_each due lead %d is above due_lead_seconds %d" % (lead_default(d), e["due_lead_seconds"])   # review 2: the same top the worker caps a read lead at
    for x in _nows([b.get("steps"), b.get("on_fail")]):
        why = now_too_far(x, lim)
        if why: return why
    return None


def mapping_within(m, e):
    """None when a mapping (already valid by check_mapping) fits the limits e its automation runs under (effective), else why"""
    if m.get("max_items", 0) > e["mapping_items"]: return "max_items %d is above mapping_items %d" % (m["max_items"], e["mapping_items"])
    n = (m.get("next") or {}).get("limit")
    if n is not None and n > e["request_pieces"]: return "next limit %d is above request_pieces %d" % (n, e["request_pieces"])
    return None
