from base import About
from calls import FollowCallPractice, RecapPractice
from jobs import MakeAgentJob
from pkg import Automation, copy, do, exists, fact, fact_on, own_identity
from ..connections.call_ended import CallEnded
from ..connections.services import VexaMeetings
from ..setup.groups import VexaCalls
from ..setup.keys import ENDED_EVENTS, FOLLOW, MEETING, RECAP, STARTED_EVENTS, TRANSCRIPT, VEXA_USER
from ..tools.templates import FileCall


# ── Calls from Vexa's hook: each event for a call makes or updates its Meeting and Transcript (Calls' kinds), keyed by the
#    Meetings id in meetings:group's key space, filed in the person's own Meetings and Transcripts under their Grant.
#    What a call's ended event froze is one declared Mapping (CallEnded), applied by the core's map step: a null or missing field
#    writes nothing and refuses nothing. The call (its create, its status by newer on status_at) and the Transcript keep their own
#    runs: a create makes the call with vexa_id as Meetings sends it (a mapped node's match field is its key's text), and the
#    Transcript needs platform and native_meeting_id, which the call does not, so a whole-run refusal there never costs the call.
#    started_at has its own run: it comes on meeting.started as well, which the ended fields never read from. Each step is its own
#    write, so the About link closes both the call's and the Transcript's run: whichever runs second on a call's first event links
#    it, in any worker order ───────
class CallFromHook(Automation):
    """a Meetings event for a call makes the call, keyed by its Meetings id, in its person's own Meetings, sets its status from the
    newest event (status_at guards the order), and links its Transcript About it once the Transcript is there. A call already there
    writes nothing, nor does an older event's status or the link again"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type in VexaMeetings.events,
            exists(fact.body.data.meeting.id), exists(fact.body.data.meeting.user_id), exists(fact.body.created_at), exists(fact.body.data.meeting.status)]
    steps = [do.use(FileCall),
             do.set_field(on=MEETING(copy(fact.body.data.meeting.id)), field="status", value=copy(fact.body.data.meeting.status),
                          newer={"field": "status_at", "value": copy(fact.body.created_at)}),
             do.link(src=TRANSCRIPT(copy(fact.body.data.meeting.id)),
                     dst=MEETING(copy(fact.body.data.meeting.id)), kind=About)]
    interval = 3600


class TranscriptFromHook(Automation):
    """a Meetings event for a call makes its Transcript, keyed by its Meetings id, and links it About the call once the call is
    there"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type in VexaMeetings.events,
            exists(fact.body.data.meeting.id), exists(fact.body.data.meeting.user_id), exists(fact.body.data.meeting.platform), exists(fact.body.data.meeting.native_meeting_id)]
    steps = [do.create(in_={"account": "transcripts", "of": VEXA_USER(copy(fact.body.data.meeting.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                       key=TRANSCRIPT(copy(fact.body.data.meeting.id)),
                       body={"kind": "Transcript", "vexa_id": copy(fact.body.data.meeting.id), "platform": copy(fact.body.data.meeting.platform),
                             "native_meeting_id": copy(fact.body.data.meeting.native_meeting_id), "connection": copy(fact.connection),
                             "vexa_user": copy(fact.body.data.meeting.user_id)}),
             do.link(src=TRANSCRIPT(copy(fact.body.data.meeting.id)),
                     dst=MEETING(copy(fact.body.data.meeting.id)), kind=About)]
    interval = 3600


class StartedFromHook(Automation):
    """when the call started, once Meetings says; the call is made first when this runs before CallFromHook"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type in STARTED_EVENTS, exists(fact.body.data.meeting.id),
            exists(fact.body.data.meeting.user_id), exists(fact.body.created_at), exists(fact.body.data.meeting.status),
            exists(fact.body.data.meeting.start_time), fact.body.data.meeting.start_time != None]
    steps = [do.use(FileCall),
             do.set_field(on=MEETING(copy(fact.body.data.meeting.id)), field="started_at", value=copy(fact.body.data.meeting.start_time),
                          newer={"field": "started_seen", "value": copy(fact.body.data.meeting.start_time)})]
    interval = 3600


class EndedFromHook(Automation):
    """a call's ended event onto its Meeting (CallEnded). When this runs before CallFromHook the call is made first, whole: the map step
    alone would make it with none of the call's own fields"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type in ENDED_EVENTS, exists(fact.body.data.meeting.id),
            exists(fact.body.data.meeting.user_id), exists(fact.body.created_at), exists(fact.body.data.meeting.status)]
    steps = [do.use(FileCall),
             do.map(mapping=CallEnded, from_=copy(fact.body))]
    interval = 3600


class RecapFromHook(Automation):
    """a call the bot transcribed that completed: a waiting AgentJob (role meetings) to recap it, keyed by its Meetings id so one a
    call, in the person's own Meetings (where their runner sees it), linked About the call."""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type == "meeting.completed", exists(fact.body.data.meeting.id),
            exists(fact.body.data.meeting.user_id), fact.body.data.meeting.segments_captured > 0]
    steps = [do.use(MakeAgentJob, title=RecapPractice.job, practice="Meeting", role="meetings",
                    in_={"account": "meetings", "of": VEXA_USER(copy(fact.body.data.meeting.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                    key=RECAP(copy(fact.body.data.meeting.id)), fields={"vexa_id": copy(fact.body.data.meeting.id)}),
             do.link(src=RECAP(copy(fact.body.data.meeting.id)),
                     dst=MEETING(copy(fact.body.data.meeting.id)), kind=About)]
    interval = 3600


class FollowFromHook(Automation):
    """a bot's call that started: a waiting AgentJob "Follow this call" (role meetings) in the person's own Meetings, About the
    call, at FOLLOW so one a call, so a chat of theirs that has the brain claims it from its inbox and follows the call with the
    practice Follow a live call. Here and not in Calls: a bot's call is filed in the person's own Meetings, which only Meetings'
    automations write to."""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type == "meeting.started", exists(fact.body.data.meeting.id),
            exists(fact.body.data.meeting.user_id)]
    steps = [do.use(MakeAgentJob, title="Follow this call", job=FollowCallPractice.job, practice="Meeting", role="meetings",
                    more=(" Start with follow_call on that Meeting, and keep following it while the call runs. Finish this Job when the call"
                          " has ended and its notes are written."),
                    in_={"account": "meetings", "of": VEXA_USER(copy(fact.body.data.meeting.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                    key=FOLLOW(copy(fact.body.data.meeting.id)), fields={"intent": "listen", "vexa_id": copy(fact.body.data.meeting.id)}),
             do.link(src=FOLLOW(copy(fact.body.data.meeting.id)),
                     dst=MEETING(copy(fact.body.data.meeting.id)), kind=About)]
    interval = 3600


class FollowEndsWithCall(Automation):
    """a call that ended (meeting.completed, bot.failed) while its "Follow this call" still waits: no one followed it, so the job
    ends and leaves the inbox; one a chat claimed is left to finish its last notes"""
    scope = VexaCalls
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == VexaMeetings, fact.body.event_type in ENDED_EVENTS, exists(fact.body.data.meeting.id)]
    steps = [do.require(on=FOLLOW(copy(fact.body.data.meeting.id)), field="stage", value="waiting"),
             do.end(on=FOLLOW(copy(fact.body.data.meeting.id)), reason="call_ended")]
    interval = 3600
