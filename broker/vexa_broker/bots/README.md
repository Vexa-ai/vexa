# bots: the saved sign-ins of meeting bots

A meeting bot that joins as a signed-in guest starts from a saved browser profile. The meetings side keeps those
profiles here and reads them back, so this is the one place where the broker hands a stored credential to its caller.
It is therefore closed off from the rest:

- **A key of its own.** `VEXA_CONNECTIONS_BOTS_KEY_FILE` names it. Without it these routes do not exist (404 for a
  known caller, 401 for anyone else). The boot refuses a key that is also another role's.
- **The key opens these routes and nothing else.** The other routes never load it, so a call signed with it is
  refused there as an unknown signature (401). These routes load no other key, so no other caller's key opens them.
- **It works without a brain.** With `VEXA_CONNECTIONS_ROUTES=bots` the broker serves only these routes and its two
  probes, and needs no other caller's key and no gateway identity.

| File | What it holds |
|---|---|
| `door.py` | the paths, the role, and the check of the key |
| `accounts.py` | `POST /api/internal/bot-account`: list, get, put, state, delete |
| `defaults.py` | `POST /api/internal/default-credential`: which account an owner uses by default on a platform |
| `livekit.py` | `POST /api/internal/livekit-server`, all but delete switched off unless `VEXA_CONNECTIONS_LIVEKIT_SERVERS=on`: a person's own LiveKit server, kept here; the one thing answered of its key is a listener's token for one room |
| `bodies.py` | the request bodies of each |
| `carry.py` | a command: the accounts moved between two brokers' states, when two brokers become one or one becomes two |

Stored under `bot/<id>`, `bot-index` and `default/bots`, encrypted by the broker's store like every other record.
Every action is in the audit trail; no log line holds a path or a byte of a profile.
