"""A tool's read steps, with the check of their size before they run."""

import threading

from core.api.connections import reader
from core.api.stream import changes
from core.api.records import count
from core.api.records import whoami
from core.api.records import search
from core.api.request import context
from core.api.request import errors

READ_OPS = ("get", "get_many", "find", "search", "walk", "count", "sum", "tally", "get_bytes", "whoami", "stream", "connection")   # connection: reader.reader_read
READ_THREADS = 4                            # a read tool's steps run on at most this many threads at once (each on its own pooled connection)
ALONE_READS = ("stream",)   # a long poll: the only step of its tool, so no other read waits on it
FIND_LIM_MAX = 100   # a find step answers at most this many; the REST door's own caps still apply
GET_MANY_MAX = 50   # a get_many step names at most this many nodes


def is_read_tool(calls):
    """True when every step reads (problems_in_tool keeps reads and writes apart)."""
    if not isinstance(calls, list) or not calls:
        return False
    return all(isinstance(step, dict) and step.get("op") in READ_OPS for step in calls)


# ── Running a read tool: the REST reads, with the caller's rights ─────────────────────────────────────────────────────

def run_reads(me, steps, vouched=False, reads=None):
    """Each read step answers what the core's own call of that name answers for the same caller and inputs: the same
    function (`reads`, the endpoint's read functions: get, get_many, find, and size for the default answer size), the same
    rights (the caller's own transaction and access rules), the same default answer size (tool_get_bytes). vouched: the tool is the
    operator's own at its current revision."""
    if len(steps) > 1 and any(step.get("op") in ALONE_READS for step in steps):
        raise errors.Fail(400, "a stream is the only step of its tool", reason="refused")
    if len(steps) < 2:
        return [run_read(me, step, vouched, reads) for step in steps]
    # A read tool's steps do not read each other's answers, so they run at once (at most READ_THREADS, each in its own
    # transaction from the pool). Each thread carries the request's thread state first: the caller's claims, a task's bound, the
    # session and the request's arrival, the worker's cause (context.thread_state).
    # Answers keep the steps' order; the first step (in that order) that failed is raised.
    state, request_db = context.thread_state(), getattr(context.AGENT, "db", None)
    answers, failures, times = [None] * len(steps), [None] * len(steps), []
    turn = iter(range(len(steps)))
    turn_lock = threading.Lock()
    threads = READ_THREADS if len(steps) > READ_THREADS else len(steps)
    finished = [threading.Event() for n in range(threads)]

    def run_some(done):
        db = [0.0, 0] if request_db is not None else None    # this thread's own database time, added to the request's after
        times.append(db)
        context.take_thread_state(state, db)
        try:
            while True:
                with turn_lock:
                    i = next(turn, None)
                if i is None:
                    return
                try:
                    answers[i] = run_read(me, steps[i], vouched, reads)
                except Exception as failure:    # kept, raised below in the steps' order
                    failures[i] = failure
        finally:
            context.take_thread_state(None)
            done.set()

    for n, done in enumerate(finished):
        threading.Thread(target=run_some, args=(done,), name="read-step-%d" % n, daemon=True).start()
    for done in finished:
        done.wait()
    if request_db is not None:
        for used in times:
            request_db[0] += used[0]; request_db[1] += used[1]
    for failure in failures:
        if failure is not None:
            raise failure
    return answers


def run_read(me, step, vouched=False, reads=None):
    op = step["op"]
    inputs = {key: value for key, value in step.items() if key != "op"}
    if op in ("get", "get_many") and inputs.get("of") == "operator" and not vouched:
        # the operator's key space is read only by a tool the operator wrote: an author's tool names no one else's keys
        raise errors.Fail(403, "of: operator is read only by the operator's own tool", reason="not_allowed")
    if op == "get":
        return reads["get"](me, inputs)
    if op == "get_many": return run_get_many(me, inputs, reads)
    if op == "find": return run_find(me, inputs, reads)
    if op in ("sum", "tally", "get_bytes"):   # the core's own sum, tally and get_bytes, as their calls answer
        return reads[op](me, inputs)
    if op == "search":
        return search.search(me, dict(reads["size"](), **as_query(inputs)))
    if op == "walk":
        return search.walk(me, as_query(inputs))
    if op == "count":
        return count.count(me, as_query(inputs))
    if op == "connection":   # the door's reader path for one node
        return reader.reader_read(me, inputs.get("node"), inputs.get("call"), inputs.get("pick"), inputs.get("after"), inputs.get("lim"), inputs.get("args"))
    if op == "stream":
        if isinstance(inputs.get("nodes"), list):
            inputs["nodes"] = reads["ids"](inputs["nodes"])
        return changes.stream(me, as_query(inputs))
    if op == "whoami":
        return whoami.whoami(me, as_query(inputs))
    raise errors.Fail(400, "unknown read %r" % (op,), reason="refused")


def as_query(inputs, leave=()):
    """Inputs as the REST door reads its query string: each value a one-item list of text (true and false as a query
    string writes them, not Python's True and False), the inputs named in leave left out."""
    return {key: [query_text(value)] for key, value in inputs.items() if key not in leave}


def query_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def run_get_many(me, inputs, reads):
    names = inputs.get("ids") if "ids" in inputs else inputs.get("keys")
    many = names if isinstance(names, list) else [x for x in str(names or "").split(",") if x]
    if len(many) > GET_MANY_MAX:
        raise errors.Fail(400, "get_many: at most %d nodes" % GET_MANY_MAX)
    return reads["get_many"](me, inputs)


def run_find(me, inputs, reads):
    lim = inputs.get("lim")
    if lim is not None and (isinstance(lim, bool) or not isinstance(lim, int) or not 1 <= lim <= FIND_LIM_MAX):
        raise errors.Fail(400, "find: lim is 1 to %d" % FIND_LIM_MAX)
    return reads["find"](me, inputs)
