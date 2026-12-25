from pkg import Key


# ── The record keys Meetings names, each written once (SDK Key): NAME(<value>) is {"key": <value>, "space": seed(<group>),
#    "prefix": <prefix>}. Its own, in meetings:group's key space: a call, its Transcript, its recap job and its people job. A Vexa
#    user's record, in the Vexa users group's (its hop to the Person: via="person", by=own_identity()) ─────────────────
MEETING = Key("meetings:group", "vexa_meeting")


TRANSCRIPT = Key("meetings:group", "vexa_transcript")


RECAP = Key("meetings:group", "vexa_recap")


PEOPLE_JOB = Key("meetings:group", "vexa_people")


FOLLOW = Key("meetings:group", "vexa_follow")


PAST_PEOPLE = Key("meetings:group", "vexa_past_people_v030")


VEXA_USER = Key("base:service-accounts-group", "account_by_vexa_user")


# ── The hook events its automations read, each list named once (VexaMeetings.events, in connections/services.py, is every event
#    of a call): the ones that carry its start (it started, or it ended) and the ones that end it. A condition reads
#    `fact.body.event_type in NAME`, and names the Connection by its class (fact.connection == VexaMeetings, "grant": VexaMeetings),
#    which compiles to the name it declares ─────────────────────────────────────────────────────────────────────────────────
STARTED_EVENTS = ["meeting.started", "meeting.completed", "bot.failed"]


ENDED_EVENTS = ["meeting.completed", "bot.failed"]
