"""Tools that keep meetings and say who and what they were about. A tool with `on` acts on the meeting open_meeting opened."""
from base import About, Attended
from pkg import Field, Node, Ref, Tool, arg, do, it, keyed

from ..models.crm import Person
from ..models.meeting import Meeting


class SaveMeeting(Tool):
    """Keep one meeting with its transcript. A meeting already kept is answered as it is: open it with open_meeting and change it with update_meeting."""
    platform = Field(max=40, required=True)
    native_id = Field(max=200, required=True)
    name = Field(max=200, required=True)
    status = Field(max=40, required=True, note="empty if not known")
    started_at = Field(max=40, required=True, note="empty if not known")
    ended_at = Field(max=40, required=True, note="empty if not known")
    lines = Field(shape={}, many=True, required=True, note="[{speaker, at, text}], oldest first")
    steps = [do.create(as_="meeting", key=keyed(arg.platform, arg.native_id),
                       body={"kind": "Meeting", "name": arg.name, "platform": arg.platform, "native_id": arg.native_id,
                             "status": arg.status, "started_at": arg.started_at, "ended_at": arg.ended_at, "lines": arg.lines})]


class OpenMeeting(Tool):
    """Open a meeting. The tools for the open meeting are offered next: update_meeting, met_in, meeting_about."""
    opens = True
    meeting = Ref(Meeting, required=True)
    steps = [do.get(id=arg.meeting)]


class UpdateMeeting(Tool):
    """Bring the open meeting up to date: its status, its end and its whole transcript."""
    on = Meeting
    status = Field(max=40, required=True, note="empty if not known")
    ended_at = Field(max=40, required=True, note="empty if not known")
    lines = Field(shape={}, many=True, required=True, note="[{speaker, at, text}], oldest first; replaces the lines kept before")
    steps = [do.edit(on=it, set={"status": arg.status, "ended_at": arg.ended_at, "lines": arg.lines})]


class MetIn(Tool):
    """Say that a person was in the open meeting."""
    on = Meeting
    person = Ref(Person, required=True)
    steps = [do.link(Attended, frm=arg.person, to=it)]


class MeetingAbout(Tool):
    """Say which deal or company the open meeting was about."""
    on = Meeting
    record = Ref(Node, required=True)
    steps = [do.link(About, frm=it, to=arg.record)]
