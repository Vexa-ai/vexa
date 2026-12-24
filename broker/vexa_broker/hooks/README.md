# hooks: what a service sends by itself, and the only part the internet reaches without a session.

A service cannot sign in. It proves itself with a secret that belongs to one hook.

| File | What it holds |
|---|---|
| `receive.py` | `POST /hooks/{hook}`, and a hook made, listed, read and revoked |
| `connection_hooks.py` | the hook a Connection declares, made for its person |
| `facts.py` | an event of a hook becomes a fact in the core |
| `screen.py` | what is screened before anything reads it |
