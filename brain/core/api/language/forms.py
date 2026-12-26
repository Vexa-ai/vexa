"""The forms a declaration's names, keys, ids and paths take, and the refusal of one that does not fit."""

import re

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")   # \Z, not $: $ also matches before a trailing newline
SEED = re.compile(r"^@seed:[a-z0-9][a-z0-9:_.-]{0,127}$")
NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
CALL = NAME
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KIND = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
# failure: on_fail only (runs/steps.py run); trigger: a grant trigger only (trigger.person)
PATH = re.compile(r"^(record|prev|fact|answer|failure|trigger|each|steps)(\.[A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$")
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_.-]{0,127}$")
NAME_IN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_./-]{0,127}$")   # snapshot: an item's name (may carry a slash)
ARG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
NOCOOKIE = re.compile(r"[Cc][Oo][Oo][Kk][Ii][Ee]|[Ss][Ee][Ss][Ss][Ii][Oo][Nn]")
NOSEND = re.compile(r"(^|[._-])send([._-]|$)")
TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
MSEG = r"[A-Za-z_$][A-Za-z0-9_$-]{0,63}"
MPATH = re.compile(r"^%s(\.%s){0,7}$" % (MSEG, MSEG))
NEXT_PATH = re.compile(r"^(answer|items|cursor)(\.%s){0,6}\Z" % MSEG)  # what a get in next.cursor or next.keep reads
MEACH = re.compile(r"^((%s\.){0,7}%s)?\[\*\]\Z" % (MSEG, MSEG))  # a bare [*] is the answer's root, a JSON array; \Z: no trailing newline
OPS = ("eq", "ne", "lt", "le", "gt", "ge", "in", "contains", "starts_with", "exists", "missing", "past", "future")
WITHIN = ("past_within", "future_within")              # value: whole seconds 1..31622400 (366 days)
FIND_OPS = OPS + WITHIN  # the set of predicate.v1 (its $defs/op), for find's where; OPS is the set of a when
NOVALUE = ("exists", "missing", "past", "future")  # past / future: a time (RFC 3339 with a zone, or whole Unix seconds)
SELF_STATUS = ("accepted", "tentative", "declined", "needsAction")  # the self attendee's answer
LITERAL_MAX = 120  # a literal field of a mapping: a string value's top, as the mapping's name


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


MAX_CONDITIONS = 16  # the most conditions one all/any list holds; the one place this number lives
