# meetings/setup

What the install writes for Meetings, and the keys its records are found by.

| File | Declares |
|---|---|
| `groups.py` | the groups MeetingsWriters and ServiceAccounts; the collections VexaCalls, VexaBots, PastCalls and MeetingsRoles |
| `first_grant.py` | FirstGrant: the Grant sign-in writes for each person, and the identity Meetings' automations run as; NewMeetings and NewTranscripts: each person's own Meetings and Transcripts collections; NewAccounts: where a person's VexaUser is filed; WritersSeeAccounts; ConnectMeetings: the page that makes the webhook; HookList |
| `keys.py` | the record keys Meetings names (MEETING, TRANSCRIPT, …), each written once |
| `meetings_role.py` | MeetingsRole: the agent role that works Meetings' and Calls' jobs |
