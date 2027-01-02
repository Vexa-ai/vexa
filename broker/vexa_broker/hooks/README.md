# hooks: what a service sends by itself, and the only part the internet reaches without a session.

A service cannot sign in. It proves itself with a secret that belongs to one hook.

| File | What it holds |
|---|---|
| `receive.py` | `POST /hooks/{hook}`, and a hook made, listed, read and revoked |
| `connection_hooks.py` | the hook a Connection declares, made for its person and ended with their last account, or with the last key kept under a Grant of theirs |
| `facts.py` | an event of a hook becomes a fact in the core |
| `end_personal.py` | once, by hand, after an older brain was moved: the addresses that belong to no Connection end |
| `screen.py` | what is screened before anything reads it |
