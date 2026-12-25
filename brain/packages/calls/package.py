"""Calls: the Meeting records the Meetings package makes, each on a live page: its people, its notes as agents write them, the
bot's state and its words while the bot is in the call (a drawer fed by transcript.live), and its recording played from any line.

The Meetings package makes and updates the records; it also files the recap job of a call that ended. Starting
and stopping a bot is the vexa-meetings Connection's bot.start and bot.stop, through the core's connection door, as the person,
under their own Grant."""
from pkg import Package
from .models import shapes, meeting, transcript, flows, action_point, brief, topic
from .models import call_guests, call_text
from .views import action_point, meeting, topic, navigation
from .tools import next_moves, coming_to_call, templates, edit_brief, set_auto_prep
from .setup import groups, recap_practice

package = Package(
    "Calls", "0.33.43",
    uses={"Base": "^1.9.0", "Shell": "^3.2.10", "People": "^1.50.0", "Jobs": "^1.12.0"},
    files=["practices/*.md"],
    audience="everyone",
    rules=["In chat, when the person opens or talks about a call, person or company: next_moves, unasked; act once they pick",
           "Asked to listen to a call: first follow_call"],
)
