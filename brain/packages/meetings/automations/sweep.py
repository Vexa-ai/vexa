from base import About
from pkg import Automation, answer, copy, do, every, exists, fact, fact_on, own_identity, record, seed
from ..connections.call_ended import BotRows
from ..connections.services import VexaMeetings
from ..setup.groups import VexaBots, VexaCalls
from ..setup.keys import MEETING, TRANSCRIPT, VEXA_USER
from ..tools.templates import FileParticipants, FileRecap


class SweepBots(Automation):
    """every hour, each Vexa user's own latest calls, read as the Person who connected it, so a call whose completed hook never
    landed is still seen to end. The VexaUsers are read in the Vexa users group's key space (account_by_vexa_user:<id>, which
    Meetings' identity is a member of): each is filed in its Person's own accounts, never in this scope, so a scope read finds none.

    A call of that list that has ended and has no Meeting (it began and ended between two looks, and no hook event of it came) gets
    one, at the same key and in the same place as CallFromHook makes it, only when it began after the Person connected
    (VexaUser.connected_at): so connecting files no call from before it, and those are read only under the Person's yes. A Meeting
    already there is left as it is. Its Transcript, its participants and its recap job come with the next look's row of the call"""
    scope = VexaCalls
    trigger = every(3600, for_each={"kind": "VexaUser", "space": seed("base:service-accounts-group")})
    steps = [do.request(connection=VexaMeetings, call="meetings.list", args={"limit": 20}, as_=copy(record.person), mapping=BotRows),
             do.create(each={"list": {"op": "filter", "args": [copy(answer.meetings), "call", {"op": "and", "args": [
                           {"op": "in", "args": [{"op": "field", "args": [{"op": "var", "args": ["call"]}, "status"]}, ["completed", "failed"]]},
                           {"op": "gt", "args": [{"op": "epoch", "args": [{"op": "field", "args": [{"op": "var", "args": ["call"]}, "created_at"]}]},
                                                 {"op": "epoch", "args": [copy(record.connected_at)]}]}]}]}},
                       in_={"account": "meetings", "of": VEXA_USER(copy(record.vexa_user), via="person", by=own_identity()), "grant": VexaMeetings},
                       key=MEETING({"copy": "each.item.id"}),
                       body={"kind": "Meeting", "vexa_id": {"copy": "each.item.id"}, "platform": {"copy": "each.item.platform"},
                             "native_meeting_id": {"copy": "each.item.native_meeting_id"}, "status": {"copy": "each.item.status"},
                             "requested_at": {"copy": "each.item.created_at"}, "started_at": {"copy": "each.item.start_time"},
                             "ended_at": {"copy": "each.item.end_time"}, "recap_job": "due",
                             "status_at": {"op": "coalesce", "args": [{"copy": "each.item.end_time"}, {"copy": "each.item.created_at"}]}})]
    interval = 3600


class CallFromSweep(Automation):
    """a call that still runs on the person's own Vexa list and has no Meeting (no hook event of it made one, as in a person's first
    minutes): its Meeting, at the same key and in the same place as CallFromHook makes it. status_at is when the bot was asked for,
    so any later event's status is newer. A Meeting already there is left as it is. A call that ended is SweepBots' own"""
    scope = VexaBots
    trigger = fact_on(kind="VexaBot", fact_kind="mapped")
    when = [exists(fact.fields.person), exists(fact.fields.user_id), exists(fact.fields.created_at),
            fact.fields.status in ["requested", "joining", "awaiting_admission", "active"]]
    steps = [do.create(in_={"account": "meetings", "of": VEXA_USER(copy(fact.fields.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                       key=MEETING(copy(record.vexa_id)),
                       body={"kind": "Meeting", "vexa_id": copy(record.vexa_id), "platform": copy(fact.fields.platform),
                             "native_meeting_id": copy(fact.fields.native_meeting_id), "status": copy(fact.fields.status),
                             "requested_at": copy(fact.fields.created_at), "status_at": copy(fact.fields.created_at)})]
    interval = 3600


class TranscriptFromSweep(Automation):
    """a call on a person's own Vexa list whose Meeting is there: its Transcript, as TranscriptFromHook makes it (same key, same body,
    filed in the Transcripts of the Person whose Vexa user the call is, found through the VexaUser record this identity wrote), and
    linked About the call. So a call whose hook events never made its Transcript (a live call with no event since its start, say)
    gets the record its words are read through (read_transcript, the page's drawer) within the hour, while it runs. A Transcript
    already there writes nothing; a call with no Meeting is left alone. It reads no record of its own: it runs on the rows the
    hourly SweepBots maps (the person's 20 latest calls), never a sweep over records"""
    scope = VexaBots
    trigger = fact_on(kind="VexaBot", fact_kind="mapped")
    when = [exists(fact.fields.person), exists(fact.fields.user_id), exists(fact.fields.platform), exists(fact.fields.native_meeting_id)]
    steps = [do.require(on=MEETING(copy(record.vexa_id)), field="kind", value="Meeting"),
             do.create(in_={"account": "transcripts", "of": VEXA_USER(copy(fact.fields.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
                       key=TRANSCRIPT(copy(record.vexa_id)),
                       body={"kind": "Transcript", "vexa_id": copy(record.vexa_id), "platform": copy(fact.fields.platform),
                             "native_meeting_id": copy(fact.fields.native_meeting_id), "connection": VexaMeetings,
                             "vexa_user": copy(fact.fields.user_id)}),
             do.link(src=TRANSCRIPT(copy(record.vexa_id)), dst=MEETING(copy(record.vexa_id)), kind=About)]
    interval = 3600


class RecapFromSweep(Automation):
    """a call the person's Vexa list says completed, with lines, while its Meeting still reads active (its hook never landed):
    the Meeting completes, and gets the waiting recap job RecapFromHook would have made, at the same key"""
    scope = VexaBots
    trigger = fact_on(kind="VexaBot", fact_kind="mapped")
    when = [fact.fields.status == "completed", exists(fact.fields.person), fact.fields.segments > 0]
    steps = [do.require(on=MEETING(copy(record.vexa_id)), field="status", value="active"),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="status", value="completed"),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="ended_at", value=copy(fact.fields.end_time)),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="status_at", value=copy(fact.fields.end_time)),   # its status changed then: every write of status writes status_at
             do.use(FileRecap)]
    interval = 3600


class RecapOfFoundCall(Automation):
    """a completed call with lines whose Meeting SweepBots made after it had ended (recap_job reads due): the waiting recap job
    RecapFromHook would have made, at the same key, once"""
    scope = VexaBots
    trigger = fact_on(kind="VexaBot", fact_kind="mapped")
    when = [fact.fields.status == "completed", exists(fact.fields.person), fact.fields.segments > 0]
    steps = [do.require(on=MEETING(copy(record.vexa_id)), field="recap_job", value="due"),
             do.use(FileRecap),
             do.set_field(on=MEETING(copy(record.vexa_id)), field="recap_job", value="filed")]   # last: a run that fails is run again whole
    interval = 3600


class ParticipantsFromSweep(Automation):
    """a call the person's Vexa list says completed (the hourly sweep's row, the person's 20 latest): its participants onto its
    Meeting and its one "Link this call's people" job (FileParticipants). Older calls get theirs from ParticipantsFromHistory."""
    scope = VexaBots
    trigger = fact_on(kind="VexaBot", fact_kind="mapped")
    when = [fact.fields.status == "completed", exists(fact.fields.person), exists(fact.fields.platform), exists(fact.fields.native_meeting_id)]
    steps = [do.use(FileParticipants)]
    interval = 3600
