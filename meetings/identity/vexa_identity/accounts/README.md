# accounts

Accounts: users, their keys and their browser sessions, and what goes when an account is deleted.

| File | Why it exists |
|---|---|
| `deletion.py` | deleting an account: asked for once, tried again until it is done, or withdrawn |
| `emails.py` | one spelling of an address: trimmed and lower-cased, for a row being created now |
| `erasure.py` | asking the Meeting API to erase the meetings of an account that is being deleted; a legal hold refuses |
| `internal_doors.py` | what other services ask about a user: id by address, address, identity, is-admin, key state |
| `key_doors.py` | the operator's routes over keys: mint one for a user, list a user's, revoke one |
| `keys.py` | mint a key: the one place an `api_tokens` row of kind `key` is made |
| `sessions.py` | the session of a signed-in browser: a credential of its own kind, apart from a key |
| `terms.py` | which versions of the operator's terms an account accepted, and when |
| `tests/` | the tests of this folder |
| `user_doors.py` | the operator's routes over users: create, find, read, change, delete |
| `users.py` | find and create a user: the rules every door over users shares, and what an operator may send about one |
