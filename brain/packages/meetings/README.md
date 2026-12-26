# Meetings

Connects a person's account at the meetings service and turns what the service sends into records: a `Meeting` and its
`Transcript` (both kinds are Calls'), then the jobs that recap the call and link its people.

| Folder | What it says |
| --- | --- |
| `connections/` | the `vexa-meetings` Connection: its host, its calls, the fields kept of each answer, its hook; and how answers map to records |
| `automations/` | from the hook, from the hourly sweep of each person's own list, from their history (only under their yes) |
| `tools/` | a person's yes to their agent reading past calls, and the templates of the calls' jobs |
| `models/` | the rows those automations keep, and the person's yes to their agent reading past calls |
| `setup/` | groups, record keys, and what sign-in gives each new account |
| `tests/` | who the sign-in Grant names |

The host is the hosted service's API, one line in `connections/services.py`. The credential broker calls no other host for this
Connection than the one in its pin file, and only at a public address: for a service of your own, change the line and give the
broker a pin file that names your host (`VEXA_CONNECTIONS_PINS_FILE`). An address inside your own network is not reached this way.
Starter's `connect_meetings` can reach one, to read.

Signing in connects the account: the credential broker posts the person's Google sign-in token to that host's connect call (`sign_in` in
`connections/services.py`), so the service knows the same person. Change the host line to send it to your own service.

A person who may see a call's Transcript and does not own the call reads its words by the meeting's own number: the words there
when they open it. Lines that arrive by themselves while the call runs are on its owner's page only.

Sending a bot by itself to a call planned in a calendar is not here: it comes with a calendar package.
