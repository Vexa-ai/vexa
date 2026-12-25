"""Meetings: what the meetings service tells the brain, and how a person's account there is connected at sign-in, with the same
Google account and no press.

    MeetingsWriters    meetings:group: its key space holds vexa_meeting:<id> and vexa_transcript:<id>, and its members are the
                       identities that write calls and Transcripts (added by the operator, never here)
    ServiceAccounts    base:service-accounts-group: its key space holds account_by_vexa_user:<id>, the index from a Vexa user to
                       the Person it belongs to

The vexa-meetings Connection and the hook automations make each call and its Transcript (Calls' kinds). What a call's ended event
froze is one Mapping applied by the core's map step, and every record key is an SDK Key, written once. Calls draws the pages."""
from pkg import Package
from .models import vexa_user, vexa_bot, agent_reads_my_calls, past_call
from .tools import templates, allow_agent_reads_my_calls
from .automations import accounts, hooks, sweep, history
from .connections import services, call_ended
from .setup import keys, groups, meetings_role, first_grant

package = Package(
    "Meetings", "2.7.5",
    uses={"Base": "^1.0", "Shell": "^3.0.10", "Calls": "^0.33.5", "Jobs": "^1.13.0"},
)
