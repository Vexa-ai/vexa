# outside: where a key may go, and the one way there.

A record in the core can be changed by whoever may write it. Where a key goes is therefore not decided by the record but by lists that are reviewed: the ones shipped in the image, or a newer signed list a deployment names.

| File | What it holds |
|---|---|
| `connection_pins.v1.json` | for each reviewed Connection: its host, how the key is sent, who may use it for which calls. `connections/from_packages.py` writes such a list for the Packages of a deployment |
| `own_keys.json` | what is known of services a person connects with a key of their own: their names, the shapes of their keys, and the domains that are never such a service |
| `own_oauth_providers.v1.json` | the OAuth providers a person's own app may be registered with |
| `signed_list.py` | the three lists above as one signed list, taken while the broker runs; it only adds to them |
| `sign.py` | the command that drafts and signs such a file |
| `address.py` | only public addresses, checked when dialled |
| `internal_gateway.py` | the one in-cluster address a deployment may name for a service inside its own cluster |
| `faults.py` | a service that is unreachable, too busy or answers unusably |
