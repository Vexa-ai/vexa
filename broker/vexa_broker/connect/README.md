# connect: how a person gives a key, and takes it back.

Everything about a key's coming and going is here, apart from its use.

| File | What it holds |
|---|---|
| `grant.py` | the routes of the signed-in person for a Grant they wrote |
| `accounts.py` | accounts connected at the service's own page: listed, connected, disconnected, deleted |
| `consent.py` | an unfinished setup, and the consent at the provider's page: begun, bound to its person and session, finished once |
| `sign_in.py` | a Connection whose key is got by signing in |
| `own_key.py` | a service of the person's own: kept, used, dropped |
| `own_app.py` | the same with an OAuth app the person registered |
