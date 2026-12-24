# accounts

Accounts: their browser sessions, and what goes when an account is deleted.

The routes over users and keys are in `app.py`.

| File | Why it exists |
|---|---|
| `emails.py` | one spelling of an address: trimmed and lower-cased, for a row being created now |
| `erasure.py` | deleting an account: the Meeting API erases what it stores for the person first, then the account goes |
| `internal_doors.py` | what other services ask about a user: id by address, address, identity, is-admin, key state |
| `key_doors.py` | the operator's routes over keys: mint one for a user, list a user's, revoke one |
| `keys.py` | mint a key: the one place an `api_tokens` row of kind `key` is made |
| `sessions.py` | the session of a signed-in browser: a credential of its own kind, apart from a key |
| `tests/` | the tests of this folder |
| `user_doors.py` | the operator's routes over users: create, find, read, change, delete |
| `users.py` | find and create a user: the rules every door over users shares, and what an operator may send about one |
