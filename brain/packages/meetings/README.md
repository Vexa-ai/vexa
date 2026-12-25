# Meetings

Connects a person's account at the meetings service and turns what the service sends into records: a `Meeting` and its
`Transcript` (both kinds are Calls'), then the jobs that recap the call and link its people.

| Folder | What it says |
| --- | --- |
| `connections/` | the `vexa-meetings` Connection: its host, its calls, the fields kept of each answer, its hook; and how answers map to records |
| `automations/` | from the hook, from the hourly sweep of each person's own list, from their history (only under their yes) |
| `models/` | the rows those automations keep, and the person's yes to their agent reading past calls |
| `setup/` | groups, record keys, and what sign-in gives each new account |
| `tests/` | who the sign-in Grant names |

The host is the hosted service's API, one line in `connections/services.py`. The credential broker calls no other host for this
Connection than the one in its pin file, and only at a public address: for a service of your own, change the line and give the
broker a pin file that names your host (`VEXA_CONNECTIONS_PINS_FILE`). An address inside your own network is not reached this way.
Starter's `connect_meetings` can reach one, to read.

Sending a bot by itself to a call planned in a calendar is not here: it comes with a calendar package.
