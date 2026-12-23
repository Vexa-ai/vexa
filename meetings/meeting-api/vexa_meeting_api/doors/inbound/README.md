# inbound

Who is calling, and may they: every check made at the service's door, before a route does any work.

## Why it exists

A request must be refused in one place, the same way for every route. So the checks live here and nowhere
else. Nothing in this folder knows a meeting's tables or imports another group; the groups import this.

On a request the order is: the Gateway's signed identity is read first, then the key's scopes and the
shared-turn refusal run on every route, then a route's own check (`regime`, `workspace_write`) or the
caller's own credential (`meeting_token` for a Bot, `replay_guard` for the Runtime). `privacy_label`
stamps the answer on the way out.

`identity_token.py` is a copy of the reader in `meetings/identity`; a check holds the copies equal.

## The tree

```
doors/inbound/
  README.md              this page
  __init__.py            the door: the checks other folders and create_app use
  caller.py              the caller's user id from the signed header, or a 401
  identity_token.py      the Gateway's signed identity, read and checked (gateway-identity.v1)
  meeting_token.py       the one credential a Bot holds, bound to its session
  caller.py              the person a request is for, and a time given in a query
  route_scopes.py        the key scopes each route needs, read from the route table (routes.v1)
  regime.py              verbs that need a person present, refused to an unattended worker
  replay_guard.py        is this callback the Runtime's, sent now, to this door, and not seen before
  workspace_write.py     may this caller put a meeting into a shared workspace
  privacy_label.py       answers say whether they carry a person's meeting data
```

## Tests

`tests/` proves that each door refuses who may not come in: a token of another session, a replayed or late
callback, a key without the scope, an unattended worker. `test_keys_of_running_bots.py` holds the token,
the password and the signature equal, byte for byte, to those of earlier releases.
