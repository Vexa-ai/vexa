"""Calls · meetings, their words and what came of them, with the jobs that follow a call."""
from pkg import Automation, Collection, Entry, Field, Package, Ref, Seeded, Tool, View, arg, change_on, copy, do, it, record, ui
from base import About, Named
from jobs import JobPractice, MakeAgentJob


class Meeting(Named):
    """A call."""
    title = Field(max=200)
    platform = Field(max=40)
    status = Field(max=40)
    native_meeting_id = Field(max=120)
    started_at = Field(max=40)


class Transcript(Named):
    """What was said in a call."""
    words = Field(max=20000)


class ActionPoint(Named):
    """Something a call left to do."""
    state = Field(values=["open", "done"])


class CallRecords(Collection):
    """Where the package keeps its jobs and practices."""


class RecapPractice(Seeded):
    """How a call is summed up."""
    kind = JobPractice
    inside = CallRecords
    once = True
    owns = ["base"]
    body = {"job": "Recap this call", "base": "Write what was decided, then what is left to do.", "version": "v1"}


class FollowPractice(Seeded):
    """How a call is followed while it runs."""
    kind = JobPractice
    inside = CallRecords
    once = True
    owns = ["base"]
    body = {"job": "Follow a live call", "base": "Read each new line and note what is asked of us.", "version": "v1"}


class RecapAgain(Tool):
    """Ask for a call's summary again."""
    meeting = Ref(Meeting, required=True)
    steps = [do.use(MakeAgentJob, title=RecapPractice.job, about=arg.meeting, practice="Meeting", role="meetings", handle="job", link=About)]


class RecapWhenDone(Automation):
    """a call that ended is summed up"""
    scope = CallRecords
    trigger = change_on(kind="Meeting", field="status")
    when = [record.status == "completed"]
    steps = [do.use(MakeAgentJob, title=RecapPractice.job, about=copy(record.id), practice="Meeting", role="meetings", in_=CallRecords,
                    key=copy(record.id))]
    interval = 86400


class Meetings(Entry):
    label = "Meetings"
    kind = Meeting
    icon = "meeting"
    order = "-started_at"


class MeetingView(View):
    on = Meeting
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Platform", "value": it.platform}])])


package = Package("Calls", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1", "Jobs": "^1.0"})
