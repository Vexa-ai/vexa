# mcp

The door for **Agents**. Anna's own Claude, a program of Boris and the agent of the **Brain** itself all come in here, in the protocol MCP that such programs speak.

- **Concern:** the protocol MCP.
- **Without it:** no Claude and no other ready-made agent could come in, for each would have to be taught our own addresses first.
- **With the others:** it asks [tools](../tools/README.md) what the **Tools** are and who may call which, [nodes](../nodes/README.md) who the caller is, and hears from [changes](../changes/README.md) that a **Node** is another one.
  Only [server](../server/README.md) asks it, by the [Doors](#doors).
- **Tried alone:** one question and its answer, with no database and no network: the doors of [tools](../tools/README.md) are put aside by the test. The open connections are tried nowhere here.

## Anna's Claude closes a task

Anna says to Claude: «The task about the contract is done.»

```
1  Claude comes in with the key Anna gave it    it hears who it is and how much waits for Anna   endpoint.py
2  it opens the task                            the Tools for a task are offered now             endpoint.py
3  Claude is told: your list is another one     so it asks for the list again                    live.py, tell.py
4  it calls «close task»                        with the version of the task that it read        endpoint.py
5  the answer, or the refusal, goes back        in the Brain's own words                         endpoint.py
```

This folder gives nobody a **Right** and has no rule of its own about it.

## The files

- [endpoint.py](endpoint.py): **one question, one answer**, in the form of the protocol; and what an agent is told when it comes in.
- [live.py](live.py): **the connections that stay open**. One thread holds all of them, so a thousand that are quiet cost little.
- [tell.py](tell.py): **what is said in them**, and it is one thing only: your list of **Tools** is another one now. It finds that out too, and by which **Nodes** to notice it.
- [test_endpoint.py](tests/test_endpoint.py): what is not understood runs nothing, and what was written is never answered with a no.

## What always holds

- **One way for all.** An agent inside and one outside ask the same questions here. Only the key differs: of a person's program, or of one job.
- **A refusal is not dressed up.** What the **Brain** refused reaches the agent in the same words.
- **What was read is what is changed.** A **Tool** that changes the open **Node** asks which version the agent read. When somebody changed it meanwhile, nothing is written.
- **A lost answer does no harm.** The same call with the same number is done once.
- **When a job is over, its key does nothing any more.**
- **In an open connection nothing is said about any Node.** So one that outlives its key tells nobody anything.
- **Who waits holds up nobody.** A hundred agents that sleep cost no more than their connections.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

`caller` is `Caller` of [request](../request/README.md), made by the server: a program, a job or a machine key. `caller.session` is what stood in the header `Mcp-Session-Id`, already known to be
this caller's; with the key of a job it is the session of that job and no other. A header with somebody else's session, or one that is gone, is refused by the server: 404 `no_session`, and the
client begins anew.

### endpoint.py · `answer(caller, message) -> Answer | Waits`

| Takes | What it is |
|---|---|
| `message: dict` | one JSON-RPC message, already read. A list of them is refused before it comes here |

`Answer(body: dict | None, session: str | None)`. `body` is the JSON-RPC answer; `None` for a message that wants none, and then the server says 202. `session` is set only by `initialize`, and
the server puts it into the header. With the key of a job `initialize` gives back the session of the job and begins none.

`Waits` of [changes](../changes/README.md): the **Tool** waits for something new, such as a new **Node** or what is said in a meeting. The answer goes into its form by `Waits.then`, and the server sends it
when it is time; a refusal at the end of the wait takes the same way. No thread stands still for it, so a hundred agents that sleep cost no more than their connections.

| When | What comes out |
|---|---|
| an unknown method | JSON-RPC error -32601 |
| `params`, `arguments` or `_meta` that are no object, a `name` that is no text | JSON-RPC error -32602 |
| a **Tool** that changes the open **Node**, and is not one of the job's own | its `inputSchema` also asks for `open_rev`, the `rev` of that **Node** as the agent read it. It is taken out of `arguments` and handed over beside them. Without it: 400 `invalid`. Another version by now: 409 `changed`, with the `rev` of now |
| something waits for the person, such as a yes | the first answer of a session, `initialize`, says in its `instructions` how much there is of each part; `whoami` names all of it under `waiting`. No other answer does, for it asks the **Broker** and each **Package**. Not in a job |
| the job of a key is over, done or put down | the key opens nothing any more: 401 `sign_in` to every question, a repeated last call with the same number too: its first one was done. When it ends while a call is at work, that call is refused, 409 `over` |
| a job called the **Tool** by which it hears | beside the answer stand `over` and `live`: [jobs](../../../shared/contracts/jobs/README.md) |
| one of these two could not be read | `unread: true` beside the answer. What the **Tool** did stays done |
| a call comes twice, because its answer was lost | `_meta` of the call may have a number under `brain/request`: with the same one it is done once |
| the core refused what a **Tool** did | an answer with `isError: true` and the refusal's own words, unchanged |

A session has no door to end it: a job is put down by the **Tool** it names, and a session nobody uses goes by its days. `DELETE /mcp` is 405, which the protocol allows.

Methods: `initialize`, `ping`, `tools/list`, `tools/call`. Protocol 2025-06-18.

### live.py · `open_live(caller, connection) -> None`

| Takes | What it is |
|---|---|
| `caller` | as above; without a session only a change of the whole list is told |
| `connection` | `Open` of [request](../request/README.md): the open answer of the server, its head not yet sent. From here on it is this file's, and is closed here |

It comes back at once: one thread holds all of them, so the `write` of a connection must not wait for a slow client: it says False instead. It refuses with 503 `busy`, before anything was sent, when as many are
open as the Settings allow, in all or for one caller. A connection is closed after the time of its Setting, when the client is gone, and when a look at the list is refused; the client then opens it again. 
The list is looked at again when a **Node** changed that it follows from: the caller, their **Groups**, the **Packages** there, what is open. Many changes at once are one look. A session that is used at
another copy of the API is noticed at the next ping, within 50 seconds.

The **Settings** this folder reads, what each means and its usual value: [settings.sql](../../sql/nodes/settings.sql), the one list of them.
