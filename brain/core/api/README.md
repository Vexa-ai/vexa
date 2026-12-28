# api

The process around the database. It lets people, agents and packages in, and does the work that waits.

## Why it is here

The database holds everything and decides who may see it, but it speaks SQL and does nothing by itself. Something has to say who is
calling, speak HTTP, and act when the time comes. That is this process.

## How it works

```
a person   ──> signin ─┐                         ┌──> records ──────┐
an agent   ──> mcp ────┼──> server ──> request ──┼──> tools ────────┼──> the database decides
a package  ────────────┘                         └──> connections ──┘──> the broker ──> other services
nobody     ──> runs: automations and agents, by the same way
```

The database decides about access: the API says honestly who is calling and asks, and the answer is yes, or no with the reason. One rule
is still judged here too: a person who came in by open sign-in gives nobody outside a share in what is theirs (`limits/budget.py`). The
database holds the same rule, and every difference between the two answers is counted (`limits/write_rules.py`); the copy here goes when
the count has stayed at none. It connects
as the role `core_app` alone, which owns nothing. What it keeps between two calls is only a copy or a count of what it can read again,
so any number of these processes run side by side.

For example, Anna opens a note. `server/` finds the row for `GET /v1/node/{id}` and that it is Anna; `records/` asks the database in a
transaction opened as her; the database gives the note, or says there is none. She cannot tell a note she may not see from one that
does not exist.

## The tree

The list goes from the ground up: each folder stands only on those before it. When a folder needs something of one after it, it
names it in its `needs_above.py`, and `server/wiring.py` hands it in at the start. The code check (`shared/checks/gates/codegate`) holds this.

```
api/
  README.md       this page
  ports.py        what the API reaches outside itself: the broker, the sign-in provider, the open web, the database's connections
  request/        who acts, one transaction, one bound on time, a refusal in plain words
  language/       what an automation, a tool or a mapping may say; ops/ the functions an expression may call
  records/        read and write records
  stream/         the stream of changes: who listens, who wakes, the one leader that keeps it
  limits/         the operator's limits and the write budget
  signin/         a person comes in, stays in, leaves
  erase/          erasing a record, and a person's own account
  connections/    a person's other services, through the broker
  runs/           what happens without a person: the queue, the worker, schedules; steps/ what an automation's step does
  agent/          an agent's run: turns, model, chat, tasks
  tools/          what is offered for the record in front of you
  mcp/            an agent comes in
  pages/          the web pages: the panel, the installed sites, the sign-in pages
  test_doors/     doors for tests only: test accounts and the end-to-end person
  server/         the table of routes, the doors, and the start that puts it together
  requirements.txt, osv-scanner.toml   what it is installed with, and the known findings of its check
```

## Where to look

| The question | The place |
|---|---|
| which paths are there, and who may call them | `server/routes.py`; the promise to callers is `shared/contracts/api.v1` |
| who is this caller | `server/caller.py` |
| what does the database hear | `request/context.py`, `request/transaction.py` |
| what reaches the broker | `connections/calls.py` |
| why did this run start, or not | `runs/triggers.py`, `runs/schedules.py`, `runs/outcomes.py` |
| why is this tool not offered | `tools/offer.py` |
| how busy is it | `GET /ops/counters`, for an operator; `server/counters.py` |

## How a refusal reads

| Answer | When |
|---|---|
| 400 | the request itself is wrong, or names another version than `/v1/` |
| 401 | nobody signed in, or a token that is missing, forged or over |
| 403 | seen, and not allowed |
| 404 | not there, or not to be seen: the two read the same |
| 409 | the record changed since it was read, or the write does not fit what is there |
| 429 | a limit is reached |
| 503 | the database was busy past the bound of the request: ask again |

An edit says which revision it read, so nobody overwrites what they have not seen. Each answer carries `X-Request-Id`, and the log one
line with the same id, the call, the status and the time: no body, path, token or caller. A line about an erase names nobody either, for
the log outlives the person: it has the number of the erase's stop, a fact on the person's own record, or the hash of the delete's start,
which the queue of deletes has. Only a line on work left undone for somebody who is still here, such as a permission not written at
sign-in, has that person's id, so that an operator can see to it.

## Acts signed with a person's own key

Some acts want more than a session: the exact text, signed with the person's own key (`records/signed.py`). The same text is taken once.
The signature gives no right: the database still asks what the signer may do.

Erasing oneself is one. It takes away what the person alone holds: their records that nobody else may see or change or belongs to, that
stand in no collection which stays, and whose kind no package declared to keep; what they wrote on other records; their connections and
the hooks they made. What somebody else may see stays with them, and so does the bare fact that the person acted there. Their own record
becomes an empty one that says it was erased. The rule itself is `core_erase_self` in `core/sql`.

## Run and check it

From the folder `brain/`:

```
python3 core/tests/api/run.py              # every promise that needs no database, in seconds
python3 core/tests/api/run.py runs/        # those of one folder
python3 -m core.api.server.app             # serve it, with the settings of a deployment
```
