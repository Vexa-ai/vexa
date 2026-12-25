# meetings/automations

What Meetings does by itself, as its own identity, when an event comes in or on its interval.

| File | Declares |
|---|---|
| `hooks.py` | from the meetings service's events: CallFromHook, TranscriptFromHook, StartedFromHook, EndedFromHook, RecapFromHook, FollowFromHook, FollowEndsWithCall |
| `sweep.py` | from the hourly read of each person's own list of calls: SweepBots, CallFromSweep, TranscriptFromSweep, RecapFromSweep, RecapOfFoundCall, ParticipantsFromSweep |
| `history.py` | past calls, read only under the person's own yes: HistoryUnderYes, RecapFromHistory, ParticipantsFromHistory |
| `accounts.py` | which Person a Vexa user is: VexaUserFromConnect, VexaUserFromAccount; and PastCallsPeopleJob |
