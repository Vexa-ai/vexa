# people

What every group may ask about an account: find it, show it, and how its key is stored.

This folder imports the tables and nothing else of the service, so every other group may import it.

| File | Why it exists |
|---|---|
| `account_view.py` | an account as a route may show it: every stored credential left out or masked |
| `credential_class.py` | which kind of credential a stored row is: a key, or the session of a signed-in browser |
| `key_hash.py` | how a key or a browser session is stored: as a hash of its value, never as the value |
| `load.py` | find the account an id names |
| `masking.py` | how a stored credential is shown: never its value, only that it is set and a masked tail |
| `pending_deletion.py` | the stamp of an account whose deletion was asked for and is not finished |
| `tests/` | the tests of this folder |
