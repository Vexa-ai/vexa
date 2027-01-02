"""What is asked at /v1 and /mcp: each question is read here and handed to the one door that answers it."""

import json

from core.api.changes import since
from core.api.changes.wait import Waits
from core.api.connections import events, model
from core.api.erase import ask as erase_ask
from core.api.mcp import endpoint, live
from core.api.nodes import count, find, offered, packages, read, rights, settings, walk, whoami, write
from core.api.nodes import bytes as files
from core.api.nodes.asked import whole
from core.api.request.forms import Page
from core.api.request.refusal import Refusal
from core.api.request.time_limit import WAIT_SECONDS
from core.api.runs import seen
from core.api.server.answer import JSON, STREAM, said
from core.api.server.arguments import body_of, invalid, need, query_of
from core.api.signin import signed
from core.api.tools import call, payer, site, taking_jobs
from core.api.tools import session as sessions

LONGEST_PLACE = 60_000                      # letters of a `next`: with the rest of the address it has to come back in 65,536

# ---- reading -------------------------------------------------------------------------------------------------------------------

def who_am_i(asked): return whoami.who_am_i(asked.caller)


def get_node(asked):
    """* One Node; of a job that waits also why nobody takes it."""
    node = read.get_node(asked.caller, asked.parts["id"], query_of(asked, values="wants").get("wants"))
    untaken = taking_jobs.why_untaken(asked.caller, node)
    return {**node, "untaken": untaken} if untaken else node


def get_text_at(asked):
    rev = asked.parts["rev"]
    if not rev.isdecimal(): raise invalid("rev is a number.")
    return read.get_text_at(asked.caller, asked.parts["id"], int(rev))


def get_nodes(asked):
    """* Several by their ids, or one by its name."""
    said_so = query_of(asked, texts="key in", lists="ids", values="wants or_none")
    if "key" in said_so:
        node = read.get_node_by_name(asked.caller, said_so["key"], said_so.get("within"), said_so.get("wants"), said_so.get("or_none"))
        return said(None) if node is None else node
    if "or_none" in said_so: raise invalid("or_none goes with a key.")
    return read.get_nodes(asked.caller, *need(said_so, "ids"), said_so.get("wants"))


def find_nodes(asked): return find.find(asked.caller, **query_of(asked, "kind words in right_of order after", "fields", "where linked ended most links count"))


def walk_links(asked):
    how = query_of(asked, "node kind way after", "fields", "depth most")
    need(how, "node", "kind")
    given = walk.walk(asked.caller, **how)
    # all ways that are still to be gone stand in `next`, and it comes back in an address
    if len(given.get("next") or "") > LONGEST_PLACE:
        raise Refusal(413, "too_big", "Too many ways lead on from here to go on by an address. Ask for fewer steps (depth), and then from the Nodes it leads to; fewer at a time does not help.")
    return given


def get_people(asked): return find.people(asked.caller, **query_of(asked, "group after", "ids", "most"))


def get_waiting(asked): return offered.waiting(asked.caller)


def get_rights(asked): return rights.rights_given(asked.caller, **query_of(asked, "after", values="most"))


def get_tally(asked):
    """* How many there are of what `where` says; or, with `ladder` and `counts`, how much hangs on each step of a ladder."""
    how = query_of(asked, "of", lists="by", values="where bucket ladder counts")
    if "ladder" in how or "counts" in how:
        need(how, "ladder", "counts")
        if len(how) > 2: raise invalid("With ladder and counts nothing else is asked: where, of and by stand in each of counts.")
        return count.by_ladder(asked.caller, **how)
    need(how, "where")
    return count.tally(asked.caller, **how)


def get_changes(asked):
    """* What is new after `place`. With `seconds` it waits so long for something, and no thread stands still for it."""
    how = query_of(asked, "place", "nodes", "most seconds")
    place, nodes = how.get("place"), how.get("nodes")
    most, seconds = whole(how.get("most"), "most", 1, since.MOST, 100), whole(how.get("seconds"), "seconds", 0, WAIT_SECONDS, 0)
    if not seconds: return since.changes_since(asked.caller, place, nodes, most)
    return since.next_changes(asked.caller, place, nodes, most, seconds)


def get_bytes(asked):
    """* A picture of a common form as it is, for the panel to draw. Anything else is only bytes: opened here it would be a page of our own address."""
    file = files.get_bytes(asked.caller, asked.parts["id"])
    type, more = file.type.split(";")[0].strip().lower(), (file.headers or {}).get("Content-Security-Policy")
    return file._replace(type=type if type in files.SHOWN else "application/octet-stream", headers={
        **(file.headers or {}), "Content-Security-Policy": "sandbox" + (", " + more if more else ""), "Cross-Origin-Resource-Policy": "same-origin"})


# ---- writing -------------------------------------------------------------------------------------------------------------------

def make_node(asked): return _one(asked, "make")
def edit_node(asked): return _one(asked, "edit", id=asked.parts["id"])
def make_link(asked): return _one(asked, "link")
def end_link(asked): return _one(asked, "unlink")
def add_fact(asked): return _one(asked, "add_fact")


def _one(asked, op, **more):
    """One operation, answered like several. What the body says beside `request` and `try_only` is what that operation takes."""
    fields = body_of(asked)
    number, try_only = fields.pop("request", None), fields.pop("try_only", False)
    given = write.write(asked.caller, [{**fields, **more, "op": op}], number, try_only)
    new = op in ("make", "link", "add_fact") and not given["results"][0].get("already") and not (given.get("again") or given.get("tried"))
    return said(given, 201 if new else 200)


def write_many(asked):
    """* Several operations as one write: all or nothing."""
    fields = body_of(asked, "ops request try_only")
    return write.write(asked.caller, *need(fields, "ops"), fields.get("request"), fields.get("try_only", False))


def put_bytes(asked):
    """* The body is the file itself, and Content-Type its type. So `request` and `try_only` stand in the address."""
    type, how = asked.request.headers.get("content-type", "application/octet-stream"), query_of(asked, "request", values="try_only")
    given = files.put_bytes(asked.caller, asked.parts.get("id"), asked.request.body, type, how.get("request"), how.get("try_only", False))
    return said(given, 200 if "id" in asked.parts or given.get("again") or given.get("tried") else 201)


def install(asked):
    """* What is in force, what would change, put it in: shared/contracts/package. It may take longer than another request."""
    fields = body_of(asked, "packages group in_force seen only_these decided try_only request_id")
    fields["request"] = fields.pop("request_id", None)
    return packages.install(asked.caller, **fields)


def get_setting(asked): return settings.get_settings(asked.caller, query_of(asked, "at").get("at"))


def set_setting(asked):
    """* `value` is what it is from now on, and null is «no limit»; `take_back`: true, there is none of its own here any more. `for`: a limit for this one in the Group `at`."""
    fields = body_of(asked, "key value at for take_back")
    key, back = *need(fields, "key"), fields.get("take_back") is True
    if back == ("value" in fields): raise Refusal(400, "invalid", "Say one of the two: value, or take_back: true.")
    return settings.set_setting(asked.caller, key, fields.get("value"), fields.get("at"), back, fields.get("for"))


# ---- the work of agents and Automations --------------------------------------------------------------------------------------

def waiting_jobs(asked):
    how = query_of(asked, values="seconds")
    return taking_jobs.waiting_work(asked.caller, whole(how.get("seconds"), "seconds", 0, WAIT_SECONDS, 0))


def take_job(asked): return said(taking_jobs.key_for(asked.caller, *need(body_of(asked, "node"), "node")), 201)


def get_runs(asked):
    """* The runs of one Automation; without its name, all that stopped."""
    how = query_of(asked, "automation", values="most")
    if not how: return seen.stopped(asked.caller)
    return seen.runs_of(asked.caller, *need(how, "automation"), how.get("most"))


def change_runs(asked):
    """* A run that failed: again, or put aside. An Automation: on or off for a Group."""
    fields = body_of(asked, "run aside automation on group")
    if "run" in fields: return seen.again(asked.caller, fields["run"], fields.get("aside", False))
    return seen.switch(asked.caller, *need(fields, "automation", "on", "group"))


def call_tool(asked):
    fields = body_of(asked, "name inputs request open open_rev")
    return call.call_tool(asked.caller, *need(fields, "name"), fields.get("inputs") or {}, fields.get("request"), fields.get("open_rev"), open_node=fields.get("open"))


def event_came(asked):
    """* The Broker brings what an outside service said."""
    fields = body_of(asked, "node source body")
    need(fields, "node", "source", "body")
    return said(events.came(fields), 201)


def who_pays(asked): return payer.who_pays(asked.caller)


def ask_model(asked):
    """* One question of a job to the model its person chose, or to the one the Brain pays for."""
    fields = body_of(asked, "messages tools number choose")
    messages, number = need(fields, "messages", "number")
    try: return model.ask_model(asked.caller, asked.token, messages, fields.get("tools") or [], number, choose=fields.get("choose") is True)
    except Refusal as no:
        if no.why in ("full_today", "no_payer"): payer.ask_anew(asked.token.model["connection"])
        raise


def read_site(asked):
    """* The public pages of the site that this job names, for the job that is done by one question."""
    return site.read_site(asked.caller, asked.token.job)


# ---- signed with a person's own key --------------------------------------------------------------------------------------------

def do_signed(asked):
    """* What somebody signed with their own key. An erase goes to erase/, which checks the signature itself."""
    fields = body_of(asked, "content signer signature request try_only")
    content, signer, signature = need(fields, "content", "signer", "signature")
    if not all(isinstance(one, str) for one in (content, signer, signature)): raise invalid("content, signer and signature are texts.")
    if _act_of(content) == "erase": return erase_ask.ask(asked.caller, {"content": content, "signer": signer, "signature": signature})
    return signed.do_signed(asked.host, asked.caller, content, signer, signature, fields.get("request"), fields.get("try_only", False))


def _act_of(content):
    try: return json.loads(content)["act"]
    except (KeyError, TypeError, ValueError): return None           # do_signed says what is wrong with it


# ---- MCP ----------------------------------------------------------------------------------------------------------------------

def mcp(asked):
    """* One message of an agent. Its list of Tools and all it means stand in mcp/."""
    given = endpoint.answer(_in_session(asked), body_of(asked))
    return given.then(_mcp_answer) if isinstance(given, Waits) else _mcp_answer(given)


def _mcp_answer(given):
    if given.body is None: return Page(b"", JSON, 202)
    return said(given.body, headers={"Mcp-Session-Id": given.session} if given.session else None)


def mcp_live(asked):
    """* Stays open and says when the list of Tools has changed."""
    if STREAM not in asked.request.headers.get("accept", ""):
        raise Refusal(405, "not_this_way", "Send a message here by POST, or ask for text/event-stream.")
    live.open_live(_in_session(asked), asked.open())


def _in_session(asked): return sessions.in_session(asked.caller, asked.request.headers.get("mcp-session-id"))
