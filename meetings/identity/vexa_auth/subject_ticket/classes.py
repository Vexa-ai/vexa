"""What a ticket may open, who may issue it, and for how long at most."""
from __future__ import annotations

TRANSCRIPT_READ = "transcript.read"      # a meeting's transcript, or a share link to it
BOT_DISPATCH = "bot.dispatch"            # send / stop a bot, plan a meeting row
CHAT_AUTONOMOUS = "chat.autonomous"      # an autonomous agent turn in the person's session
DESK_WRITE = "desk.write"                # write, create or reset a person's desk
ROOM_BILLS_TO = "room.bills_to"          # name who pays for a room
ROUTINE_TURN = "routine.turn"            # a routine's turn, message or notice in the person's chat
CLASSES = (TRANSCRIPT_READ, BOT_DISPATCH, CHAT_AUTONOMOUS, DESK_WRITE, ROOM_BILLS_TO, ROUTINE_TURN)
#: Classes a ticket may open for a person named in `peers` rather than as `sub`/`addr`.
PEER_CLASSES = frozenset({DESK_WRITE})
MEETINGS, AGENT, MAIL, GATEWAY = "meetings", "agent", "mail", "gateway"
ISSUERS = (MEETINGS, AGENT, MAIL, GATEWAY)
ISSUER_CLASSES = {
    # a meeting the person owns ended / started / was shared: post-meeting processing
    MEETINGS: frozenset({TRANSCRIPT_READ, CHAT_AUTONOMOUS, DESK_WRITE, ROOM_BILLS_TO}),
    # a routine the person turned on in their own session; a message an agent sent them
    AGENT: frozenset({ROUTINE_TURN, BOT_DISPATCH}),
    # an authenticated invite or reply: the bot for that meeting, the reply's turn, attendee desks
    MAIL: frozenset({BOT_DISPATCH, TRANSCRIPT_READ, CHAT_AUTONOMOUS, DESK_WRITE}),
    # the person's own bearer, presented to flows-api and validated through the door
    GATEWAY: frozenset({DESK_WRITE, ROUTINE_TURN, BOT_DISPATCH}),
}
EVENT, GRANT = "event", "grant"
KINDS = (EVENT, GRANT)
_DAY = 86400
#: The longest a ticket may live, per (issuer, kind). A (issuer, kind) absent here cannot be issued.
MAX_LIFETIME = {
    (MEETINGS, EVENT): 3 * _DAY,       # post-meeting processing, its retries and its fan-out
    (AGENT, EVENT): 1 * _DAY,          # a message to a person's chat
    (AGENT, GRANT): 400 * _DAY,        # a routine, until it is turned on again
    (MAIL, EVENT): 60 * _DAY,          # an invite is a ticket until the meeting it names
    (GATEWAY, EVENT): 600,             # one request the person made
    (GATEWAY, GRANT): 400 * _DAY,      # a routine the person armed with their own session
}
