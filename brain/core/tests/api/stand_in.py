"""One object standing in for the API's own parts in a test: its functions answer in place of the real ones.

    stand_in(fake)      fake.write, fake.get_node, ... answer wherever the API calls records/batch.write, records/nodes.get_node, ...
    stand_in(None)      the real ones again

A function the object lacks stays the real one. A function put on the object later is used from then on; a value (AGENT, Fail) is read
when stand_in is called. Importing this file also hands each folder what it asks of the folders above it, as server/app.py does at start.
"""
import contextlib, importlib
import sys
import types

from core.api.server import wiring

wiring.wire()   # hands the folders what they ask of the ones above

# part of the object -> file -> the names it may answer for
NAMES = {
    "": {
        "request/errors": "Fail",
        "request/context": "AGENT take_thread_state thread_state",
        "request/transaction": "tx ALL may_see U",
        "request/time_bound": "long_lived unheld",
        "request/postgres": "pool",
        "records/batch": "write",
        "limits/budget": "limit NODE_BUDGET",
        "records/bytes": "pub_node",
        "erase": "erased stopped",
        "records/keys": "key_ids",
        "records/kinds": "kind_of kind_named KIND_NAMES KINDS",
        "records/nodes": "get_node body_text get_nodes get_revision",
        "records/operations": "Existing op_begin! OPS",
        "records/requests": "once",
        "records/settings": "declared core_setting settings=core_settings",
        "records/writers": "op_writer vouches holds joined_into op_member",
        "server/routes": "V1",
    },
    "connections": {"connections/grants": "new_account", "connections/calls": "declared declared=declared_now"},
    "flow": {"stream/changes": "mark top page window stream cut part", "runs/rows": "claim done release renew kept_at"},
    "limits": {"limits/limits": "KEY read"},
    "listen": {"stream/listener": "dsn ensure L Listener Waiter"},
    "reads": {"records/search": "walk search", "records/find": "find"},
    "seedkeys": {"records/keys": "key_id OPERATOR sid space_key_id"},
}
# what is answered while the object says nothing of groups: a brain where no group has put anything in force
NO_GROUPS = {("stream/changes", "groups_touched"): lambda *a: (False, frozenset()), ("runs/loading", "at_groups"): lambda *a: []}
# and while it says nothing of last use: openings are not counted (records/used.py)
NOT_COUNTED = {("records/used", "opened"): lambda *a: None}
_live_ones: set = set()


# The runs' table, for a test that has no database: a run is kept among the object's own records, as one of the older form is
def _queue(wid, automation, body):
    key = "work:%s/%s" % (automation, body["trigger"])
    try: made = _module("runs/step_kinds").act(wid, [{"op": "node", "key": key, "body": body, "as": "w"}])
    except _module("request/errors").Fail as f:
        if f.status == 409: return False
        raise
    return not made[0].get("existing")


class _Due:
    """run_due, kept in memory: since moves only when the schedule changes"""
    rows: dict = {}
    @staticmethod
    def due(wid, automation, schedule, made):
        import datetime
        at = datetime.datetime.fromisoformat(str(made).replace("Z", "+00:00")) if made else datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
        r = _Due.rows.get(automation)
        if not r or r[0] != schedule: r = _Due.rows[automation] = [schedule, at, None]
        return r[1], r[2]
    @staticmethod
    def queued(wid, automation, slot):
        r = _Due.rows.get(automation)
        if r: r[2] = slot if r[2] is None else max(r[2], slot)


def _newer(op, node, event, kinds=None):
    """a fact of the node newer than the event, as op sees it; the stand-in has no transactions, so any newer one counts"""
    fs = (_module("records/nodes").node_or_none(op, node, kinds) or {}).get("facts") or []
    return any(isinstance(f.get("id"), int) and f["id"] > event for f in fs)


RUNS = {"due": _Due.due, "due_queued": _Due.queued, "kept_at": lambda wid, node, slot: None,
        "newer": _newer, "restored": lambda wid, place: False,
        "queue": _queue, "read": lambda wid, item: _module("records/nodes").node_or_none(wid, item), "noted": lambda wid, item: None,
        "newest_of": lambda wid, automation, lim=50: [], "let_go": lambda wid, lim: 0}


def _module(file): return importlib.import_module("core.api." + file.replace("/", "."))
_real: dict = {}      # (module, name) -> what was there before


def _put(module, name, value):
    if not hasattr(module, name): return      # the API has no such part now: nothing to stand in for
    _real.setdefault((module, name), getattr(module, name))
    setattr(module, name, value)


def _live(fake, part, name, real):
    """a function that asks the object at each call, and the real one when the object has none"""
    def answer(*args, **kwargs):
        there = getattr(fake, part, None) if part else fake
        given = getattr(there, name, None)
        if given is None or given in _live_ones: given = real      # an object made of the API's own functions
        return given(*args, **kwargs)
    _live_ones.add(answer)
    return answer


class _Nothing:
    """a cursor of a database that holds nothing: every read answers no row"""
    def execute(s, *a, **k): return s
    def fetchall(s): return []
    def fetchone(s): return None
    def __iter__(s): return iter(())


_REAL_TX = importlib.import_module("core.api.request.transaction").tx


@contextlib.contextmanager
def _empty_tx(*a, **k):
    """the real transaction where the test has a database pool; else one that reads nothing"""
    if importlib.import_module("core.api.request.postgres").pool is not None:
        with _REAL_TX(*a, **k) as c: yield c
    else: yield _Nothing()


def stand_in(fake):
    for (module, name), value in _real.items():
        setattr(module, name, value)
    if fake is None:
        return
    for (file, name), answer in {**NO_GROUPS, **NOT_COUNTED}.items():
        _put(importlib.import_module("core.api." + file.replace("/", ".")), name, getattr(fake, name, answer))
    for part, files in NAMES.items():
        there = getattr(fake, part, None) if part else fake
        if there is None or isinstance(there, types.ModuleType):
            continue
        for file, names in files.items():
            module = _module(file)
            for pair in names.split():
                fixed = pair.endswith("!")      # taken as it is, so another table may name the same function
                given, _, own = pair.rstrip("!").partition("=")
                name = own or given
                real = getattr(module, name, None)
                if real is None: continue       # a name the API no longer has: nothing to stand in for
                if isinstance(real, types.FunctionType) and not fixed:
                    _put(module, name, _live(fake, part, given, real))
                elif hasattr(there, given):
                    _put(module, name, getattr(there, given))
    if not hasattr(fake, "tx"):   # loading and find open their own transaction: with no database behind the fake, it reads nothing,
        # until the test hands the fake a tx of its own: that one is asked from then on, as for every other name
        _put(_module("request/transaction"), "tx", lambda *a, **k: (getattr(fake, "tx", None) or _empty_tx)(*a, **k))
    _Due.rows.clear()
    for name, value in RUNS.items(): _put(_module("runs/rows"), name, getattr(getattr(fake, "flow", None), name, value))
    if hasattr(fake, "psycopg"):      # the driver's errors, as the test's own
        for name, module in list(sys.modules.items()):
            if name.startswith("core.api.") and hasattr(module, "psycopg"):
                _put(module, "psycopg", fake.psycopg)


def library(folder, name, value):
    """a library's name (time, datetime, deepcopy) as this value in every file of one of the API's folders"""
    for file, module in list(sys.modules.items()):
        if file.startswith("core.api.%s." % folder) and hasattr(module, name) and not getattr(getattr(module, name), "__name__", "").startswith("core."):
            setattr(module, name, value)
