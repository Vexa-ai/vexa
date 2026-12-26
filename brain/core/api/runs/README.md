# runs

What the brain does without a person: automations and agents.

## Why it is here

Much of what a brain is for happens when nobody is looking: a meeting ends and its summary should be there. That work must be done once,
by one process of many, and as the person it is for.

## How it works

```
something changed  ┐
the time came      ├──> a run waits in the queue ──> its steps, one by one ──> what happened, written down
a service called   ┘
```

For example: a meeting ends, a run starts, one of its steps asks a service for the recording's text, the next writes it down.

A run acts for the person it belongs to and can do no more than they can. A step is one of a fixed list. An agent is one such step (`agent_step.py`): the package says its prompt, tools, model role, budget and the
kinds it may write. It is off unless `BRAIN_AGENT_STEP=true`. A run as a person needs that person's Grant for their model; the model sees only
what that person may see, and nobody sees what it writes who may not see what it read. That holds for the steps after it too, and what a model wrote is sent to no
outside service. The cloud agent in
[`agent/`](agent/README.md) works beside this, for the people it is switched on for.

Four loops do this, each on its own thread (`worker.py`): what changed becomes runs (`triggers`), what came due becomes runs
(`schedules`), the runs that wait are done (`queue`), and what time ended is cleared away (`upkeep`). A slow one does not hold up the others.

## The tree

```
runs/
  README.md          this page
  above.py           What this folder asks of the folders above it
  agent/             the cloud agent, a program of its own beside the API
  agent_answers.py   What of the brain a model is shown, and which model connection a person chose for a role
  agent_loop.py      The turns of an agent: ask the model, run the tool it asks for, tell it what came back, until it is done
  agent_step.py      An agent run: one step for every agent, whatever package it comes from
  chain.py           A chain of runs: its id, what it already did, and the loop that stops it
  claim.py           The doors to any queue of records, and what is checked before a run begins
  fan_out.py         One run over many records: the records a schedule or a step names, a share at a time
  figures.py         What the loops count and time of themselves, as /readyz shows it
  loading.py         The automations that are live: read, checked, and left out with a reason
  open_web.py        The one guard on the open web: read only, and never an address that is not public
  outcomes.py        How a run ends: done, nothing to do, refused, or failed and tried again
  queue.py           The queue: runs that wait are taken and done, on several threads of this process
  repeat.py          One step done once for each of many: the linked records or the members of a list its `each` names
  rows.py            The runs' own table: a run queued, taken, held, ended, and let go when its time is over
  schedules.py       Runs due by the clock, for one record or for each of many
  state.py           What the worker's loops share: who the worker is, its queue and the automations in force
  step_values.py     What a step writes, worked out from its declaration: its fields, its source, its keys; and whether an account's collection may take it
  steps.py           The steps of a run in their order, each written as the automation's own identity
  steps_mapping.py   Steps that map a service's answer onto records
  steps_request.py   The step that calls a service through the credential broker, and pages through its answer
  steps_sealed.py    Steps that copy sealed records and check the copies
  steps_totals.py    Steps that write a total over linked records
  triggers.py        Which automations a change starts, and what each is given to read
  upkeep.py          What time brings on: grants that lapse, records that end with their owner, runs kept long enough, and the rights connections declare
  worker.py          The worker: started with the API, stopped with it
  __init__.py        the folder is a package
```

## What always holds

- No code of a package runs: only data, read as steps.
- A run that stopped half way is taken again by another.
- One process leads and does the work. With `BRAIN_RUNS_EVERYWHERE=true` every process takes runs from the queue, each run held by a short
  lease that is renewed while it goes on; the runs of one record still go one at a time, in their order. The other loops stay with the one
  that leads.
- A step reads public addresses only. A stand may let in the names of its stand-ins, and only when all of them end in `.test`.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py runs/      # no database
```
