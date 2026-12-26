"""Which tools an open record offers, and why one does not fit."""

import json
import re
from typing import NamedTuple

from core.api.language import forms
from core.api.language import when as language_when
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import problems as tools_problems
from core.api.tools import session

ANY_KIND = "Node"                           # `on: "Node"`: offered whatever kind the open node is
OPEN_FIELDS = ("id", "rev")                 # what {"$open": ...} may name
OFFERS_STEP = 49   # the code step a replica needs to read on, when, needs_change and opens
LIKE_OPEN_STEP = 51   # the code step a replica needs to check like_open when a tool runs
LEASE_STEP = 56   # the code step a replica needs to read lease and opens: "<field>"
OPENS_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class Offer(NamedTuple):
    """What a tool declares about when it is offered. A tool that declares none of it is offered whatever is open."""

    on: str | None
    when: dict | None
    needs_change: bool
    opens: bool | str   # true: the first answer's node is open; "<field>": the node that field of it names
    like_open: tuple = ()       # input names, each naming another node of the open node's kind (checked when the tool runs)
    lease: str | None = None   # "take" (the record the first step answers is the session's lease) or "end"

    def opens_field(self):
        """the field of the first answer's record that names the node to open (opens: "<field>"), or None"""
        return self.opens if isinstance(self.opens, str) else None

    def declares_anything(self):
        return self.on is not None or self.when is not None or self.needs_change or self.opens


class OpenNode(NamedTuple):
    """The node open in a session, as the caller may read it."""

    id: str
    rev: int
    kind: str | None
    body: dict
    facts: dict                 # fact kind -> body of the newest fact of that kind (only the kinds some `when` reads)
    caller_can_change: bool


# ── What a tool declares ──────────────────────────────────────────────────────────────────────────────────────────────

def offer_of(tool):
    """The Offer a tool declares, or None when what it declares cannot be read. A tool whose declaration cannot be read
    is not offered at all: it fails closed instead of being offered to everyone."""
    if offer_problems(tool):
        return None
    opens = tool.get("opens")
    return Offer(on=tool.get("on"), when=tool.get("when"), needs_change=tool.get("needs_change") is True,
                 opens=opens if isinstance(opens, str) else opens is True, like_open=tuple(tool.get("like_open") or ()),
                 lease=tool.get("lease"))


def declares_offer(tool):
    """True when a tool says any of on, when, needs_change, opens or like_open (offer_of reads them)."""
    return (tool.get("on") is not None or tool.get("when") is not None or tool.get("needs_change") is True
            or tool.get("opens") is True or isinstance(tool.get("opens"), str) or bool(tool.get("like_open")))


def declares_lease(tool):
    """True when a tool says lease, or opens a node a field names (code below LEASE_STEP would ignore either)"""
    return tool.get("lease") is not None or isinstance(tool.get("opens"), str)


def offer_problems(tool):
    """What is wrong with the offer fields of a tool, in plain words ([] when nothing is)."""
    on = tool.get("on")
    problems = tools_problems.offer_fields(tool, on)
    when = tool.get("when")
    if when is not None:
        if on is None:
            problems.append("when needs on: it reads the open node")         # nothing to read when no kind is named
        problems += when_problems(when)
    if tool.get("needs_change") is True and on is None:
        problems.append("needs_change needs on: it is about the open node")
    return problems + tools_problems.offer_like_open(tool, on)


def when_problems(when):
    """A `when` is the automation grammar, and every path in it reads the open node: record.<field>, or
    record.facts.<kind>.<field> for the newest fact of that kind."""
    try:
        language_when._when(when, 1, "when")
    except forms.Bad as refusal:
        return [str(refusal)]
    return ["when reads only record.<field> or record.facts.<kind>.<field>: %s" % path
            for path in paths_in(when) if not path.startswith("record.")]


def paths_in(when):
    """Every path a `when` reads, at any depth (an op-tree condition's too)."""
    return language_when.when_paths(when)


def fact_kinds_read(when):
    """The fact kinds a `when` reads through record.facts.<kind>.<field>."""
    kinds = set()
    for path in paths_in(when) if when else []:
        pieces = path.split(".")
        if len(pieces) >= 4 and pieces[0] == "record" and pieces[1] == "facts":
            kinds.add(pieces[2])
    return kinds


def every_replica_reads_offers(deployed_step, schema_record, need=OFFERS_STEP):
    """True when no replica that ignores on, when, needs_change and opens can be serving, so a Tool that declares them
    may be written. Code below `need` would offer such a tool to everyone and run it whatever is open (fail open).

    deployed_step: this process's BRAIN_SCHEMA_SEQ, None on a stand that is not deployed (one process, nothing older).
    schema_record: the deploy's newest (seq, compat_min). Readiness keeps every replica whose code step is below
    compat_min out of service, so compat_min >= need means every serving replica reads them. With no compat_min in the record,
    its seq is the lowest step served."""
    if deployed_step is None:
        return True
    if not schema_record:
        return False                        # deployed, and the record cannot be read: refuse rather than guess
    seq, compat_min = schema_record
    lowest_code_served = compat_min if compat_min is not None else seq
    return lowest_code_served >= need


# ── Does a tool fit what is open ──────────────────────────────────────────────────────────────────────────────────────

def failed_check(offer, open_node):
    """None when the tool is offered with this node open (None: nothing open);
    else the name of the first check that fails."""

    if offer.on is None:
        return None   # a tool for no particular node: offered whatever is open

    if open_node is None:
        return "on"                         # nothing is open, so no tool for an open node

    if offer.on != ANY_KIND and open_node.kind != offer.on:
        return "on"                         # a tool for one kind is not offered on another

    if offer.needs_change and not open_node.caller_can_change:
        return "needs_change"               # the caller may read this node but not change it

    if offer.when and not language_when.holds(offer.when, {"record": record_seen_by_when(open_node)}):
        return "when"                       # the node is not in the state the tool is for

    return None


# Read with the caller's rights: a node the caller may not see answers as missing (the same refusal as one that does not exist).
# A plain read, never a lock: a caller may name a node it may only read, and must not hold up its owner's edits.
NODE_KIND = """SELECT n.body FROM node n WHERE n.id = %s AND core_may_see(n.id)"""


def refuse_unlike_open(c, name, offer, open_node, args):
    """like_open, checked inside the caller's transaction `c`: every input it names that the call gives must name a node the
    caller may see, of the open node's kind, and not the open node itself. Else 400, naming the input. It narrows what a call
    may name, never which tools are offered (that stays on, when and needs_change). Run before the batch (for the message)
    and again after the batch's steps, in the batch's own transaction (call.run_writes): a refusal there rolls the batch back."""
    for field in offer.like_open:
        if field not in args:
            continue                                 # an input the call leaves out names nothing
        value = args[field]
        try:
            node_id = str(transaction.U(str(value), field))
        except errors.Fail as exc:
            raise errors.Fail(400, "%s: input %s is not a node id" % (name, field), input=field, reason="like_open") from exc
        if node_id == open_node.id:
            raise errors.Fail(400, "%s: input %s names the open node itself, not another %s" % (name, field, open_node.kind),
                              input=field, reason="like_open")
        found = c.execute(NODE_KIND, (node_id,)).fetchone()
        if found is None:
            raise errors.Fail(400, "%s: input %s names no node the caller may read" % (name, field), input=field, reason="like_open")
        text = found[0]
        body = json.loads(text) if isinstance(text, str) and text.startswith("{") else None
        kind = body.get("kind") if isinstance(body, dict) else None
        if kind != open_node.kind:
            raise errors.Fail(400, "%s: input %s names a node of kind %s; the open node is of kind %s" % (name, field, kind, open_node.kind),
                              input=field, reason="like_open")


def record_seen_by_when(open_node):
    """The open node as a `when` reads it: its body, plus `facts`, the newest fact of each kind some `when` reads."""
    return dict(open_node.body, facts=open_node.facts)


# ── Tools as listed: keep only those that fit ─────────────────────────────────────────────────────────────────────────

def listed_offer(listed_tool):
    """The Offer a tools/list entry carries in its _meta (the endpoint's listing puts it there),
    or None for a tool that declares none."""
    fields = (listed_tool.get("_meta") or {}).get("brain/offer")
    return offer_of(fields) if fields else None


def only_fitting(me, listed, session_id):
    """tools/list for this session: every tool that declares nothing, and the declaring ones that fit the open node.
    When no listed tool names `on`, the list is answered as it is, with no database read."""
    offers = {tool["name"]: listed_offer(tool) for tool in listed["tools"]}
    declared = [offer for offer in offers.values() if offer is not None]
    if not any(offer.on is not None for offer in declared):
        return listed
    kinds = set()
    for offer in declared:
        kinds |= fact_kinds_read(offer.when)
    open_node = session.open_node_of(me, session_id, kinds)
    fitting = []
    for tool in listed["tools"]:
        offer = offers[tool["name"]]
        if offer is None or failed_check(offer, open_node) is None:
            fitting.append(tool)
    return {"tools": fitting}
