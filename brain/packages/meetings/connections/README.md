# meetings/connections

How Meetings talks to the meetings service.

| File | Declares |
|---|---|
| `services.py` | VexaMeetings: the Connection to the meetings service's API: the calls a person makes with their own key, the fields kept of each answer, and the events it takes |
| `call_ended.py` | the mappings from an answer to records: CallEnded (what a call's ended event froze, onto its Meeting), BotRows (the person's list, one VexaBot a call) and PastCallRows (the same under their yes, one PastCall a call) |
