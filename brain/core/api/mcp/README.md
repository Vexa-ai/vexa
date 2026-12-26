# mcp

The door for agents such as Claude: one address where an agent signs in as a person and calls tools.

## Why it is here

Agents speak one protocol, MCP. This folder speaks it, so that nothing else has to.

## How it works

```
initialize ──> a session        tools/list ──> what fits now        tools/call ──> tools/call.py, as the person
```

This folder is only the door: the sign-in, the message that comes in, the answer that goes out. What the tools are is in
[`tools/`](../tools/README.md). An agent does everything as the person who signed it in, and gets no right of its own.

For example, an agent opens a record in its session. The tools that fit change, and `live_sessions.py` tells it so at once.

## The tree

```
mcp/
  README.md          this page
  auth.py            The sign-in of an agent's client: discovery, the consent page and the way back
  auth_clients.py    Who may ask for a connector's sign-in: registered clients, and clients named by their own document
  auth_tokens.py     The connector's codes and tokens: sealed, opened, used once and revoked
  endpoint.py        The /mcp endpoint: one JSON-RPC message in, one answer out
  live_sessions.py   The held MCP streams: one hub thread serves them all, and one tool list is kept per kind of caller
  __init__.py        the folder is a package
```

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py mcp/      # no database
```
