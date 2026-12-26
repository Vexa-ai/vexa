from base import About
from calls import LinkPeoplePractice, RecapPractice
from jobs import MakeAgentJob
from pkg import StepTemplate, answer, copy, do, fact, own_identity, record
from ..connections.services import VexaMeetings
from ..setup.keys import MEETING, PEOPLE_JOB, RECAP, VEXA_USER


class FileCall(StepTemplate):
    """The Meeting of the call a hook event names, in its person's own Meetings, at the one key a call has. A Meeting already there
    is left as it is, so each automation that writes onto a call starts with it, and whichever runs first makes the call whole. The
    automation's when asks for the event's id, user_id, status and time."""
    steps = [do.create(in_={"account": "meetings", "of": VEXA_USER(copy(fact.body.data.meeting.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                       key=MEETING(copy(fact.body.data.meeting.id)),
                       body={"kind": "Meeting", "vexa_id": copy(fact.body.data.meeting.id), "platform": copy(fact.body.data.meeting.platform),
                             "native_meeting_id": copy(fact.body.data.meeting.native_meeting_id), "status": copy(fact.body.data.meeting.status),
                             "requested_at": copy(fact.body.data.meeting.created_at), "status_at": copy(fact.body.created_at)})]


class FileRecap(StepTemplate):
    """The waiting recap job of the call a row of the person's own list names (record.vexa_id), at RecapFromHook's key, so a call
    never gets two: in the person's own Meetings (fact.fields.person, the per_person row's), About the call. RecapFromSweep and
    RecapFromHistory end with it."""
    steps = [do.use(MakeAgentJob, title=RecapPractice.job, practice="Meeting", role="meetings",
                    in_={"account": "meetings", "of": copy(fact.fields.person), "grant": VexaMeetings},
                    key=RECAP(copy(record.vexa_id)), fields={"vexa_id": copy(record.vexa_id)}),
             do.link(src=RECAP(copy(record.vexa_id)),
                     dst=MEETING(copy(record.vexa_id)), kind=About)]


# ── Who was in each call: once the sweep sees a call completed, the service's own participants for it, read as the Person whose bot
#    it was (their Grant, never a shared key or a browser), are kept on the Meeting once (Meeting.participants: name and source each,
#    as the service gives them). Linking them to the person's People is the "Link this call's people" job's. A participant is a
#    name only: no email is kept ─────────────────────────────────────────────────────────────────────────────────────────────


class FileParticipants(StepTemplate):
    """The participants of the call a row of the person's own list names (record.vexa_id), onto its Meeting, then its one "Link this
    call's people" job. A Meeting whose job is filed (people_job) is never asked again; otherwise the service's participants for it,
    asked as that person, onto the Meeting, with the Meetings id of the sitting the service answered for (participants_from). The
    service answers for the newest sitting of the call's link (its invitees and its distinct speakers), so on a recurring link a
    later sitting may answer: participants_from then differs from the call's vexa_id and readers treat the names as shared, never as
    this call's. Then the job, filed in the person's own Meetings beside the recap job, keyed vexa_people:<its Meetings id>, About
    the call: after the names, so the job always finds them. Each step is its own write (no rollback), so people_job, the field the
    guard reads, is written last: a run that fails anywhere is run again whole on the next row of the call (participants_from and
    participants written again, the create and the link writing nothing new), and a Meeting whose job is filed is never asked again.
    A call whose answer fails keeps nothing, so it is asked again the next time a sweep maps its row. The row needs platform and
    native_meeting_id (the automation's when). ParticipantsFromSweep and ParticipantsFromHistory end with it, so a call gets one job
    whichever row comes first."""
    steps = [do.require(on=MEETING(copy(record.vexa_id)), field="people_job", value=None),
             do.request(connection=VexaMeetings, call="meeting.participants",
                        args={"platform": copy(fact.fields.platform), "native_meeting_id": copy(fact.fields.native_meeting_id)}, as_=copy(fact.fields.person)),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="participants_from", value=copy(answer.meeting_id)),   # first: a rerun writes it again
             do.set_field(on=MEETING(copy(record.vexa_id)), field="participants", value=copy(answer.participants)),   # written again on a rerun
             do.use(MakeAgentJob, title=LinkPeoplePractice.job, practice="Meeting", role="meetings",
                    in_={"account": "meetings", "of": copy(fact.fields.person), "grant": VexaMeetings},
                    key=PEOPLE_JOB(copy(record.vexa_id)), fields={"vexa_id": copy(record.vexa_id)}),
             do.link(src=PEOPLE_JOB(copy(record.vexa_id)), dst=MEETING(copy(record.vexa_id)), kind=About),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="people_job", value="filed")]   # last: the guard closes only when all is kept
