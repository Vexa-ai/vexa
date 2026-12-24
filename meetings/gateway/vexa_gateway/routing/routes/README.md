# routes

The gateway's routes. `create_app` registers these modules in the order below, and a request takes the first
route that matches it, so the order is part of the behaviour.

| File | Why it exists |
|---|---|
| `__init__.py` | says how the modules are used |
| `own.py` | the rows the gateway answers itself: `/health`, `/status`, `/version`, `/auth/me`, and `/internal/mcp/taint` for an MCP server of the version before |
| `meetings.py` | bots, bot accounts, transcripts, recordings, meetings and chat, forwarded to the Meeting API |
| `calls.py` | `/calls/*`: a call's link, joining, a guest's keyless rows, ending |
| `connect.py` | `POST /connect`, and the door for the routes forwarded with no key |
| `user.py` | `/user/*`: a person's own settings |
| `account.py` | `/account/*`: a hosted deployment's account page, where its web app is named |
| `mcp.py` | `/mcp`: the MCP server behind the same door and the same key |
| `sockets.py` | the websockets, and the voice-note rows beside them |
