"""Which Tools the caller has now: the general ones, and those of Packages that fit what is open."""

import json
from typing import NamedTuple

from core.api.language.check_value import ID
from core.api.language.tool import check_tool
from core.api.language.tool_step import reads
from core.api.request.fault import say_fault
from core.api.request.outside import this_moment
from core.api.request.remembered import Memory
from core.api.request.transaction import as_caller
from core.api.tools import always_there, fits, names, session

_SOUND = Memory(3600)       # (Tool, version) -> was it whole when it was looked through. A version never changes, so this cannot grow old


class Tool(NamedTuple):
    """A line of core_tools_for."""
    id: str
    rev: int
    body: dict
    package: str | None
    package_name: str | None
    group: str | None           # where its Package is installed
    since: int
    trusted: bool               # a Keeper of «all», or «all» itself, wrote it as it is now

    @property
    def only_reads(self):
        return all(reads(step) for step in self.body["steps"])

    @property
    def edits_open(self):
        """It changes the text of what is open: with `on` it can edit nothing else."""
        return "on" in self.body and any(step["op"] == "edit" for step in self.body["steps"])


def tools_for(caller, open_node=None):
    """* The general ones and those of Packages that fit the open Node."""
    now = session.now_in(caller)
    job, open_node = session.job_of(caller, now), open_node or now.open
    tools = tools_of(caller)
    offered, _ = names_in(job, tools)
    looked = {id: look_at(caller, id, [tool.body for tool in offered.values()]) for id in {now.job, open_node}}
    moment = this_moment()
    given = [*always_there.offered(asks_first=bool(job and job.asks_first))]
    for name, tool in sorted(offered.items()):
        if takes_another(caller, tool): continue
        part = part_of(job, tool, tools)
        if fits.why_not(tool.body, looked[works_on(now, part, open_node)], moment):
            continue
        given.append({"name": name, "tool": tool.id, "text": names.in_words(tool), "inputs": tool.body.get("input_schema") or always_there.NO_INPUTS,
                      "reads": tool.only_reads, "confirm": waits_for_yes(tool, job, part), "needs_open_rev": tool.edits_open and part is None})
    return given


def takes_another(caller, tool):
    """It takes a job, and a key that is for one job never takes another."""
    return caller.through == "job" and tool.body.get("lease") == "take"


def part_of(job, tool, tools):
    """Which part it does in the job of the session, or None. A job names its Tools by their plain names, and another Tool may have the same one. So only a
    Tool that the Brain trusts can have a part, and only one of the Package that declared the job, or the only one of this name. tools: all the caller has."""
    if not job or not tool.trusted:
        return None
    alike = [other for other in tools if other.trusted and other.body["name"] == tool.body["name"]]
    return job.part_of(tool.body["name"]) if len(alike) < 2 or tool.package == job.work["package"] else None


def names_in(job, tools):
    """What each Tool is called by in this session: names.called."""
    return names.called(tools, {tool.id for tool in tools if part_of(job, tool, tools) is not None})


def plain_name(caller, name):
    """How its Package calls the Tool that was called by this name: that may have been its full name, or its id."""
    if "__" not in name and not ID.fullmatch(name):
        return name
    _, tool = names.found(*names.called(tools_of(caller)), name)
    return tool.body["name"]


def works_on(now, part, open_node):
    """The Node a Tool is for. The Tools of a job are for the job, whatever the agent has opened since: they take no id. The one that hears listens elsewhere, and is told where."""
    return now.job if part not in (None, "hear") else open_node


def tools_of(caller):
    """Every Tool of a Package that reaches the caller, and that they see. One that is broken is left out, and named in the log by its id."""
    with as_caller(caller) as base:
        rows = base.execute("SELECT tool, rev, body, package, package_name, at_group, since, tool_by_keeper FROM core_tools_for(%s)", (caller.account,))
    tools = {}
    for row in rows:
        body = _whole(row.tool, row.rev, row.body)
        if body is not None:
            tools.setdefault(row.tool, Tool(row.tool, row.rev, body, row.package, row.package_name, row.at_group, row.since, bool(row.tool_by_keeper)))
    return list(tools.values())


def look_at(caller, node, tools):
    """The Node that is open, with the Facts these Tools ask about. None: nothing is open, or the caller does not see it any more."""
    if node is None:
        return None
    with as_caller(caller) as base:
        return session.look(base, node, set().union(*(fits.facts_read(tool) for tool in tools)))


def waits_for_yes(tool, job, part):
    """Does a person say yes before this is done: the Tool says so, or the job does of all that changes something, but for its own Tools."""
    return bool(tool.body.get("confirm")) or bool(job and job.asks_first and part is None and not tool.only_reads)


def _whole(id, rev, text):
    """Its text, or None when it could not work or has a Step that no Tool may have, such as one that gives a Right. It came with a Package, so it may file
    something."""
    try:
        body = json.loads(text)
        sound = _SOUND.get((id, rev))
        if sound is None:
            wrong = check_tool(body, shared=False, of_package=True)
            sound = not wrong
            _SOUND.keep((id, rev), sound)
            if wrong:
                raise ValueError(wrong)
        return body if sound else None
    except ValueError as error:
        say_fault("tools/list: Tool %s" % id, error, None)
        return None
