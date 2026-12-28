# work

What happens without a person at the keyboard: automations and agents.

## How it works

Work waits in a queue. Someone takes a piece for a limited time and writes the result.

```
waiting ──> taken, for a time ──> finished
   ^              │
   └──────────────┘  given back, or the time ran out
```

For example, an automation writes a summary after each meeting. The meeting ends, a piece of work appears, a worker takes it.
The worker's machine dies. When the time runs out another worker takes the same piece, and the summary is written once.

An automation acts for the person it belongs to and can do no more than they can. An agent is offered the tools that fit the record
it has open. What either writes says in the history for which work it was written.

A run of an automation is no record. It waits, runs and ends in a table of its own, so it is in no search and a long history of runs slows
nothing. Its automation keeps only the last one. How long the others stay is a setting; unset, they all do.
A run an outside event started that failed stays, and its event whole, until an operator settles it.

A limit works the same way for both: an operator sets 100 runs, each run is one fact, and the 101st is refused.

## The tree

```
work/
  README.md            this page
  queue.sql            what is there to do, and who has taken it
  runs.sql             the runs of automations: each once, and what is kept of them
  due.sql              when a schedule is due, kept as a row; a copy's history kept out of the stream after a restore
  worker.sql           who the worker is, and what only it may write
  agent-sessions.sql   what is this agent doing now
  events.sql           events from outside: they end after their term, in the facts alone; a named one keeps its head
  limits.sql           how much may be used, and how much is
```

## What always holds

- A piece of work is finished once.
- One lease has one holder.
- A limit is a record. It is written in no code.

## Also in this folder

- `broker-sight.sql` The broker's sight of a person's record that a failed connect could not take back: one row until the worker takes it back.
