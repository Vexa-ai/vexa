# accounts

Accounts: their browser sessions, and what goes when an account is deleted.

The routes over users and keys are in `app.py`.

| File | Why it exists |
|---|---|
| `erasure.py` | deleting an account: the Meeting API erases what it stores for the person first, then the account goes |
| `sessions.py` | the session of a signed-in browser: a credential of its own kind, apart from a key |
| `tests/` | the tests of this folder |
