from pkg import Entry
from ..models.action_point import ActionPoint
from ..models.meeting import Meeting


# Topics have no sidebar entry: a Topic's page is reached from a call's Mentioned.


class ActionsEntry(Entry):
    """The sidebar lists action points as Actions, by stage: suggested, to do, waiting."""
    under = "crm"   # the Shell's section it folds under
    label = "Actions"
    rank = 20
    kind = ActionPoint
    icon = "task"
    order = "stage"
    columns = ["stage", "title", "owner", "owner_name", "side", "due"]
    view = {"linked": {"owner": {"link": "Owes", "dir": "out", "kind": "Person", "names": "name"},
                       "meeting": {"link": "About", "dir": "out", "kind": "Meeting", "names": "title"}},
            "headers": {"owner": "Owner", "owner_name": "As heard"},
            "labels": {"stage": {"suggested": "Suggested", "todo": "To do", "waiting": "Waiting on others", "done": "Done", "dismissed": "Dismissed"}, "side": {"ours": "We owe", "theirs": "They owe"}},
            # the board: a column per open stage, each point a card with its moves
            "board": {"start": "board", "name": "title", "owner": "owner", "sub": "owner_name", "at": "said_at", "src": "meeting", "labels": {"todo": "To do", "waiting": "Waiting on others", "done": "Done"}, "done": "done",
                      "about": "Action points from your meetings, linked back to the moment they were agreed",
                      "empty": {"suggested": "Nothing new from your calls", "todo": "Nothing to do", "waiting": "Nobody owes you anything", "done": "Nothing finished yet"}}}


class MeetingsEntry(Entry):
    """The sidebar lists Meeting records as Meetings, newest first."""
    under = "meetings"   # the Shell's section it folds under
    label = "Meetings"
    rank = 10
    kind = Meeting
    icon = "meeting"
    order = "-started_at"
    columns = ["started_at", "title", "prep", "status"]   # an empty column is not drawn
    # A meeting is named by its title, else the bot's name for the call (Meeting.name), else an Untitled word; its platform on a
    # small line under its name; the live ones on top, the rest grouped Today, then by month, with filters by platform.
    view = {"name": ["title", "name"], "untitled": {"field": "platform", "words": {"google_meet": "Untitled Meet call", "zoom": "Untitled Zoom call", "teams": "Untitled Teams call"}, "else": "Untitled call"}, "sub": ["platform"], "group": "started_at",
            "headers": {"title": "Meeting", "started_at": "Started", "status": "{brand}", "prep": "Prep"},
            # a failed call's press under its red badge: the bot sent to the same call again
            "retry": {"label": "Send again", "connection": "vexa-meetings", "call": "bot.start", "args": ["platform", "native_meeting_id"]},
            # who was in it: the page asks Meetings per row, as the person who looks
            "people": {"label": "People", "connection": "vexa-meetings", "call": "meeting.participants", "args": ["platform", "native_meeting_id"],
                       "field": "attendees"},   # a call that was sent in: no service to ask, its own list
            # a call's result says why it ended when Meetings said: the reason it ended, else how its transcription went, else
            # whether its bot got in; else its status
            "reasons": {"status": ["completion_reason", "transcription_outcome", "bot_outcome"]},
            "tones": {"status": {"failed": "bad", "cancelled": "warn"},
                      "completion_reason": {"awaiting_admission_rejected": "bad", "platform_join_refused": "bad", "awaiting_admission_timeout": "bad", "join_failure": "bad",
                                            "auth_session_missing": "bad", "validation_error": "bad", "evicted": "warn", "startup_alone": "warn",
                                            "max_bot_time_exceeded": "warn"},
                      "transcription_outcome": {"failed": "bad", "no_output": "warn"},
                      "bot_outcome": {"never_admitted": "bad", "failed": "bad"}},
            # the header's dot: active is on (green dot, its word), the others are on their way (dot alone)
            "marks": {"status": {"active": "on", "requested": "going", "joining": "going", "awaiting_admission": "going"}},
            # which planned call and which sent bot are the same call, as data
            "same": {"lends": {"where": {"all": [{"path": "record.status", "op": "in", "value": ["scheduled", "no_show"]}, {"path": "record.vexa_id", "op": "missing"}]}, "at": "started_at"},
                     "drawn": {"where": {"all": [{"path": "record.vexa_id", "op": "exists"}, {"path": "record.native_meeting_id", "op": "exists"}]}, "at": ["requested_at", "started_at"], "last": {"all": [{"path": "record.status", "op": "eq", "value": "failed"}]}},
                     "said": 103, "match": {"lends": "meeting_url", "holds": "native_meeting_id", "min": 6}, "within": 7200, "ahead": 900, "fill": ["title", "prep", "attendees", "meeting_url"]},
            # live only while its newest event is recent: a call active 4 h, one requested, joining or waiting to be let in 30 min,
            # since the newest of status_at, started_at and requested_at
            "live": {"field": "status", "among": ["requested", "joining", "awaiting_admission", "active"],
                     "within": {"active": 14400, "requested": 1800, "joining": 1800, "awaiting_admission": 1800},
                     "from": ["status_at", "started_at", "requested_at"],
                     "stop": {"label": "Remove bot", "connection": "vexa-meetings", "call": "bot.stop", "args": ["platform", "native_meeting_id"]}},
            "upcoming": {"field": "status", "among": ["scheduled"], "from": "started_at", "within": 1209600, "switch": {"field": "bots_join"}, "blank": "prep",
                         "about": "Calls planned ahead. Where a calendar package sends {brand}, switch one off to skip it.",
                         # each tab says what shows there when it holds nothing, Upcoming how it fills: a planned Meeting, filed by
                         # the person's own agent or by a calendar package; none of the packages here plans calls from a calendar
                         "empty": "Nothing planned in the next two weeks. A planned call shows here once your own agent, or a calendar package, files it.",
                         "past_empty": "Nothing yet. Once {brand} has been to a call, it shows here."},
            "about": "Every call {brand} joins, with its transcript and who was there. Your own agent writes the recap.",
            # with no meeting at all, the first step over the list, a real press: the bot sent to a link now (the list's own Start a
            # meeting, drawn in the card); Upcoming opens while both tabs are empty
            "first": {"title": "Get your first meeting in",
                      "steps": [{"text": "Send {brand} to a meeting now: paste its link.", "command": "on"}]},
            "hide": {"field": "status", "among": ["deleted"]}, "usual": {"status": ["completed"]},   # a phone says a call's status only when it isn't Completed
            "filters": ["platform"], "period": "started_at",
            "length": {"from": "started_at", "to": "ended_at", "seconds": "duration_seconds"},
            "labels": {"prep": {"asked": "Brief requested", "ready": "Brief ready"}, "named_by": {"agent": "Named by your agent"}, "platform": {"": "All platforms", "google_meet": "Google Meet", "zoom": "Zoom", "teams": "Teams"},
                       "completion_reason": {"awaiting_admission_rejected": "Bot wasn't let in", "awaiting_admission_timeout": "Nobody let the bot in",
                                             "platform_join_refused": "Platform refused the bot",
                                             "join_failure": "Bot couldn't join", "auth_session_missing": "Bot couldn't sign in",
                                             "validation_error": "Link not accepted", "evicted": "Bot was removed", "startup_alone": "No one joined",
                                             "max_bot_time_exceeded": "Time limit reached"},   # no word for stopped: the person stops the bot at the end of most calls, so the list says Completed (the bar says Stopped)
                       "transcription_outcome": {"failed": "Transcription failed", "no_output": "No speech captured"},
                       "bot_outcome": {"never_admitted": "Bot wasn't admitted", "failed": "Bot dropped out"},
                       "status": {"requested": "Requested", "joining": "Joining", "awaiting_admission": "Waiting to be let in", "active": "Live",
                                  "completed": "Completed", "failed": "Failed", "cancelled": "Cancelled", "deleted": "Deleted",
                                  "scheduled": "Scheduled", "stopping": "Stopping", "no_show": "Nobody came"}},
}
    command = {"label": "Start a meeting", "connection": "vexa-meetings", "call": "bot.start", "ask": "meeting_url", "placeholder": "Paste a meeting link"}
