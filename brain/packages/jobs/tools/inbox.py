from base import About
from pkg import Field, Node, Ref, Tool, arg, do, now
from ..models.agent_job import AgentJob
from ..models.job_practice import JobPractice
from ..models.job_rule import JobRule


class Inbox(Tool):
    """My inbox: actions, to-dos, proposed rules, people and companies to check, topics to keep or drop, failed jobs (not TEST);
    agent jobs waiting (claim one only if its by is you or an automation your Grant names) or stuck (over 1 h: release, claim)."""
    # 300 characters at most of the text above reach an agent; a find answers the start of each body.
    # The finds run one after another on the server, so there is one find per kind where one where can say both.
    # A package with a kind of its own that waits on the person says so in every reply, by a declaration inbox:<name>.
    steps = [do.find(kind="ActionPoint", where={"all": [{"path": "record.stage", "op": "in", "value": ["suggested", "todo"]}]}, lim=50),
             do.find(kind="JobRule", where={"all": [{"path": "record.state", "op": "eq", "value": "proposed"}]}, lim=25),
             do.find(kind="Person", where={"all": [{"path": "record.check", "op": "eq", "value": "new"}]}, lim=25),
             do.find(kind="Company", where={"all": [{"path": "record.check", "op": "eq", "value": "new"}]}, lim=25),
             do.find(kind="Topic", where={"all": [{"path": "record.state", "op": "eq", "value": "proposed"}]}, lim=25),
             do.find(kind="AgentJob", where={"all": [{"path": "record.stage", "op": "eq", "value": "failed"}]}, lim=25),
             # the agent jobs the reader may claim (the core lists only those it may see and change), oldest first; then the claimed
             # ones, oldest claim first, with the claim's time (record.facts.moved.at): one claimed past its stall (1 h) is stuck
             do.find(kind="AgentJob", where={"all": [{"path": "record.stage", "op": "eq", "value": "waiting"}]}, order="seq", desc=False, lim=25),
             do.find(kind="AgentJob", where={"all": [{"path": "record.stage", "op": "eq", "value": "claimed"},
                                                     {"path": "record.facts.moved.at", "op": "past"}]}, order="at", desc=False, lim=25)]


# A practice is one record that everyone reads and only the operator changes. A rule is the record of the person who made it, linked
# About its practice and filed nowhere, so these tools write to the rule and never to the practice. Its readers find it by that About
# link (job_rules, JobPracticeView) or by kind (inbox: proposed rules).
class SteerJob(Tool):
    """The person's rule for how a job is done, from their own chat or agent: one line, in use from their next run. It is theirs
    alone. A rule it takes the place of: turn_off_rule that one too."""
    practice = Ref(JobPractice, required=True)
    text = Field(max=400, required=True, note="the rule, in one line")
    why = Field(max=300, required=True, note="why, in the person's words")
    steps = [do.create(as_="r", body={"kind": "JobRule", "text": arg.text, "source": "chat", "source_label": "From your chat", "state": "in_use", "why": arg.why}),
             do.link(About, frm="r", to=arg.practice)]


class TeachJob(Tool):
    """A rule the person gave on the page ("Do it like this next time", a Dismiss with its reason): in use from the next run, as
    their own press is their consent. origin: the Meeting or fact it came from."""
    practice = Ref(JobPractice, required=True)
    text = Field(max=400, required=True)
    why = Field(max=300, required=True)
    origin = Ref(Node, required=True, note="the Meeting or fact it came from")
    steps = [do.create(as_="r", body={"kind": "JobRule", "text": arg.text, "source": "page", "source_label": "From the page", "state": "in_use", "why": arg.why, "origin": arg.origin}),
             do.link(About, frm="r", to=arg.practice)]


class ProposeRule(Tool):
    """A job proposing a rule from the person's feedback (the same kind of thing dismissed or edited twice or more): it waits,
    proposed, for the person's Keep. An agent never keeps its own rule."""
    practice = Ref(JobPractice, required=True)
    text = Field(max=400, required=True)
    why = Field(max=300, required=True, note="the feedback it comes from: what was dismissed or edited, how often")
    origin = Ref(Node, required=True)
    steps = [do.create(as_="r", body={"kind": "JobRule", "text": arg.text, "source": "learned", "source_label": "Learned", "state": "proposed", "why": arg.why, "origin": arg.origin}),
             do.link(About, frm="r", to=arg.practice)]


class KeepRule(Tool):
    """The person keeps a proposed rule (or turns an off one back on, Undo): in use from the next run. Only at the person's word."""
    rule = Ref(JobRule, required=True)
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.rule, set={"state": "in_use"}),
             do.fact(on=arg.rule, body={"kind": "changed", "what": "in use", "why": arg.why, "where": "chat"})]


class TurnOffRule(Tool):
    """Turn a rule off (or drop a proposed one): no run follows it any more; it stays in the history, so keep_rule undoes it."""
    rule = Ref(JobRule, required=True)
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.rule, set={"state": "off"}),
             do.fact(on=arg.rule, body={"kind": "changed", "what": "off", "why": arg.why, "where": "chat"})]


class EditRule(Tool):
    """Change a rule's words (the page's Edit, or the person's chat): the next run follows the new words."""
    rule = Ref(JobRule, required=True)
    text = Field(max=400, required=True, note="the rule's new words")
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.rule, set={"text": arg.text}),
             do.fact(on=arg.rule, body={"kind": "changed", "what": arg.text, "why": arg.why, "where": "chat"})]


class SetBase(Tool):
    """The operator's own default for a job, for everyone: one more version, shown as "Vexa updated the default". The next install
    of the package that ships the practice writes the package's text again. Each person's rules stay as they are."""
    practice = Ref(JobPractice, required=True)
    base = Field(max=20000, required=True)
    release = Field(max=80, required=True, note="the package and version, such as Calls 1.0.0")
    version = Field(max=20, required=True)
    next = Field(max=20, required=True)
    steps = [do.edit(on=arg.practice, set={"base": arg.base, "version": arg.next, "last_change": "Vexa updated the default"}, expect={"version": arg.version}),
             do.fact(on=arg.practice, body={"kind": "changed", "what": "Vexa updated the default", "why": arg.release, "where": "Vexa", "version": arg.next})]


class JobBeat(Tool):
    """While you work a claimed AgentJob, every 30 s: the job, its rev and one short line of what you are doing now. Only a
    claimed job takes a beat, at the rev you read. Its page shows the line while beats arrive; past 90 s it has stopped."""
    job = Ref(AgentJob, required=True, note="this AgentJob, as you claimed it")
    said = Field(max=200, required=True, note="what you are doing now, in one short line: re-reading the last email")
    steps = [do.edit(on=arg.job, set={"stage": "claimed", "beat": now(), "said": arg.said}, expect={"stage": "claimed"})]


class TookJob(Tool):
    """Right after you claim an AgentJob: say what you are. consumer_kind: session for an open agent session a person started;
    consumer_ref: your session or run id, or your client's name if you have none. Its page shows both."""
    job = Ref(AgentJob, required=True, note="this AgentJob, as you claimed it")
    consumer_kind = Field(values=["session", "runner", "claude-runner"], required=True, note="what you are")
    consumer_ref = Field(max=120, required=True, note="your session or run id; never a token or a key")
    steps = [do.edit(on=arg.job, set={"stage": "claimed", "consumer_kind": arg.consumer_kind, "consumer_ref": arg.consumer_ref}, expect={"stage": "claimed"})]


class JobCursor(Tool):
    """A watch job's place in what it watches (intent watch), moved past the item just handled, with a beat: the job, "<the
    item's time> <its id>" and one short line of what was done. Only a claimed job takes it. The cursor stays on the job, so
    whoever claims it next resumes after that item and never handles one twice."""
    job = Ref(AgentJob, required=True, note="this AgentJob, as you claimed it")
    cursor = Field(max=80, required=True, note="\"<time> <id>\" of the last item handled: 2030-01-14T18:02:11Z 00000000-…")
    said = Field(max=200, required=True, note="what you did with it, in one short line: filed the new item")
    steps = [do.edit(on=arg.job, set={"stage": "claimed", "beat": now(), "said": arg.said, "cursor": arg.cursor}, expect={"stage": "claimed"})]
