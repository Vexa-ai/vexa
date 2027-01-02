"""What is this job: what its Package declared of it, and what stands in its Nodes?

A job is two Nodes. In one stands what the agent makes of it, and that one is the job; in the other what was asked for, and nobody changes that afterwards.

The form of a job and of what a Package declares: shared/contracts/jobs. All is read as the caller sees it, before the job is taken, and given to no agent unless
everybody in the one Group of the job sees those Nodes (must_all_be_seen); only `how` is read after.
"""

import json

from core.api.nodes import in_force, read, settings
from core.api.nodes.form import read_lines
from core.api.request.refusal import Refusal

NO_SUCH_JOB = "There is no such job for you."


# ---- what a Package says a job is

def work_of(written):
    """* What its Package declared of this very job. 404 not_found: it is no work; 409 refused: it is not whole.

    One Kind may be declared several times: a job that ends by itself, and one that lasts. Whether the Node is tied to what it would follow says which it is."""
    of_its_kind = sorted((work for work in declared() if work["kind"] == written.kind), key=lambda work: "follows" not in work)
    work = next((work for work in of_its_kind if "follows" not in work or written.leads_to(work["follows"]["link"])), None)
    if work is None: raise Refusal(404, "not_found", NO_SUCH_JOB)
    return work


def part_in_job(work, tool):
    """* Which part this Tool has in this job: "rules", "reached", "done", "failed", "put_down" or "hear". None: it is one of the others. With "done",
    "failed" and "put_down" the session has no job any more."""
    parts = {**work["tools"], "rules": work.get("rules", {}).get("tool"), "hear": work.get("follows", {}).get("hear")}
    return next((part for part, name in parts.items() if name == tool), None)


def declared():
    """What each Package said of a sort of job, with the id of that Package as `package`."""
    said_by = in_force.declared_by()
    return [{**value, "package": said_by.get(key)} for key, value in in_force.declared().items() if key.startswith("work:")]


# ---- the Node as a job

class Written:
    """The Node that is a job, as this caller sees it, or the one in which stands what was asked for. A link is read when it is asked for, by its own name."""

    def __init__(self, caller, node):
        found = read.get_node(caller, node, {"pieces": ["body"]})
        if found.get("left_out"): raise Refusal(409, "refused", "The text of this job is too long to be read.")
        self.caller, self.id, self.kind, self.rev, self.body = caller, node, found["kind"], found["rev"], found["body"]
        self._leads_to, self._asked = {}, None

    def asked(self, work):
        """The Node in which stands what was asked for with this job."""
        if self._asked is None: self._asked = Written(self.caller, self.field(work["asked"]["field"]))
        return self._asked

    def field(self, name):
        if self.body.get(name) is None: raise Refusal(409, "refused", "This job lacks what its Package says it has: %s." % name)
        return self.body[name]

    def leads_to(self, name):
        """The ids read.leads_to gives, each name asked for once."""
        if name not in self._leads_to: self._leads_to[name] = read.leads_to(self.caller, self.id, self.body, name)
        return self._leads_to[name]

    def one(self, name):
        found = self.leads_to(name)
        if len(found) != 1: raise Refusal(409, "refused", "This job does not say clearly what it belongs to: %s." % name)
        return found[0]


def read_job(written, work):
    """In the form of shared/contracts/jobs, but for `how`, `reached` and `micro_usd`, which come with the taking, and for the model and its limit of money."""
    asked = written.asked(work)
    silence = "lasting_job_silent_minutes" if "follows" in work else "agent_silent_minutes"
    job = {"node": written.id, "rev": written.rev, "title": asked.field(work["title"]), "about": written.leads_to(work["about"]),
           "for": written.caller.account, "rules": work.get("rules"), "follows": None, "listens": None,
           "silence": settings.value_of(silence) * 60, "tools": work["tools"],
           "model": None, "most_cents": None, "micro_usd": None, "search": asked.body.get(work.get("search")), "asks_first": work.get("asks_first", False)}
    if asked.body.get(work.get("changes_it")) is True: job["changes_it"] = True
    once = once_of(written, work)
    if once: job["once"] = once
    if "follows" in work: job["follows"] = {"node": written.one(work["follows"]["link"]), "hear": work["follows"]["hear"]}
    if "listens" in work:
        said, most_cents = {name: value for name, value in work["listens"].items() if name != "live"}, settings.values(fresh=True).get(work["listens"]["most_cents"])
        if not most_cents: raise Refusal(409, "refused", "Nothing says what this job may cost while it listens.")
        job["listens"] = {**said, "at_most_every": settings.value_of("listening_asks_seconds"), "most_cents": most_cents}
    return job


def once_of(written, work):
    """Of a job that is done by one question: the site it reads, the Kind of its questions, and the field of what it is about where the answers are kept. None: of any other.
    The site stands on what the job is about, and is read there: so it is the same whoever asked for the job."""
    fields, about, asked = work.get("once"), written.leads_to(work["about"]), written.asked(work)
    site = field_there(written.caller, about[0], asked.body[fields["site"]]) if fields and len(about) == 1 and asked.body.get(fields["site"]) else None
    if not site: return None
    return {"site": site, "questions": asked.field(fields["questions"]), "kept": fields["kept"]}


def where_how(written, work):
    """The Node and the field where it stands how this is done: what was asked for, or a Node beside the job that many jobs share."""
    where = work["how"]
    return (written.asked(work).id, where) if isinstance(where, str) else (written.one(where["link"]), where["field"])


def must_all_be_seen(base, nodes):
    """Once the job is taken: does whoever has it see them still, in the one Group it works in. Else the title and the words of what only its person sees would come to all there."""
    if len(read_lines(base, [*nodes], {})) != len(nodes): raise Refusal(409, "refused", "Not everybody in the Group where this job stands sees what it is about.")


def how(base, node, field):
    line = read_lines(base, [node], {"body": True}).get(node)
    text = json.loads(line.body).get(field) if line else None
    if not text: raise Refusal(409, "refused", "How this job is done is not there, or not for its person to read.")
    return text


def field_there(caller, node, name):
    """None: the Node is gone, or is not the caller's to see, or has no such field. One that is there and too long to be read is refused, not taken for gone."""
    answer = read.get_nodes(caller, [node], {"pieces": ["body"], "fields": [name]})
    found = answer["nodes"]
    if answer.get("unread") or found and found[0].get("left_out"): raise Refusal(413, "too_big", "%s is too long to be read here." % name)
    return found[0]["body"].get(name) if found else None
