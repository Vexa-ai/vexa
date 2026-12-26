from calls import Meeting
from pkg import Mapping, copy, fact, own_identity, seed
from ..models.past_call import PastCall
from ..models.vexa_bot import VexaBot
from ..setup.groups import PastCalls, VexaBots
from ..setup.keys import VEXA_USER
from .services import VexaMeetings


class CallEnded(Mapping):
    """what a call's ended event (meeting.completed, bot.failed) froze, onto its Meeting at vexa_meeting:<id> in the person's own
    Meetings: when it ended; how many transcript segments Meetings holds (the newest event's, segments_seen guarding the order);
    and, set once from the first ended event that carries each, the language Meetings transcribed it in, when the bot was let in
    and left, how the bot's part and the transcription ended, why the call ended and where a failed bot stopped. A null or missing
    field writes nothing"""
    key = "data.meeting.id"
    node = {"in": {"account": "meetings", "of": VEXA_USER(copy(fact.body.data.meeting.user_id), via="person", by=own_identity()), "grant": VexaMeetings},
            "kind": Meeting, "match": "vexa_id", "key": {"space": seed("meetings:group"), "prefix": "vexa_meeting"}}
    write = "fields"
    fields = {"ended_at": "data.meeting.end_time", "segments": "data.meeting.segments_captured",
              "transcription_language": "data.meeting.transcription_language",
              "bot_admitted_at": "data.meeting.service_provenance.bot_admitted_at", "bot_departed_at": "data.meeting.service_provenance.bot_departed_at",
              "bot_outcome": "data.meeting.service_provenance.bot_outcome", "transcription_outcome": "data.meeting.service_provenance.transcription_outcome",
              "completion_reason": "data.meeting.completion_reason", "failure_stage": "data.meeting.failure_stage"}
    rules = {"segments": {"newer": "segments_seen", "at": "created_at"},
             "transcription_language": {"once": True}, "bot_admitted_at": {"once": True}, "bot_departed_at": {"once": True},
             "bot_outcome": {"once": True}, "transcription_outcome": {"once": True}, "completion_reason": {"once": True},
             "failure_stage": {"once": True}}


class BotRows(Mapping):
    """a person's own Vexa list (GET /bots, newest first): one VexaBot row per call"""
    each = "meetings[*]"
    key = "id"
    per_person = True
    node = {"in": VexaBots, "kind": VexaBot, "match": "vexa_id"}
    fields = {"status": "status", "end_time": "end_time", "segments": "data.segments_captured", "platform": "platform", "native_meeting_id": "native_meeting_id",
              "user_id": "user_id", "created_at": "created_at"}
    as_ = {"end_time": "time", "segments": "int", "created_at": "time"}
    max_items = 20


class PastCallRows(Mapping):
    """a person's own Vexa list (GET /bots, newest first), read under their yes, one PastCall row per call with its lines; two
    pieces of 20 a run, the next run going on from the offset this one reached. Whether the call ended is its Meeting's status,
    read by RecapFromHistory (the brain's own record of the call; BotRows reads the list's)"""
    each = "meetings[*]"
    key = "id"
    per_person = True
    node = {"in": PastCalls, "kind": PastCall, "match": "vexa_id"}
    fields = {"segments": "data.segments_captured", "platform": "platform", "native_meeting_id": "native_meeting_id"}
    as_ = {"segments": "int"}
    max_items = 20
    next = {"more": "has_more", "offset": "offset", "limit": 2, "resume": True}
