# The cloud agent

The brain's own agent. It runs beside the API, in the API's process, takes jobs that a person started in the brain and
does them with a model, as that person. No client outside has to be connected.

It is not the worker (`core/api/runs/worker.py`): the worker runs automations by fixed rules, with no model.

## The two seams

- **The core** (`core_door.py`, contract `shared/contracts/agent-jobs.v1`). The running API module is handed in at start. A job is taken with the person's own tools:
  claimed, reported on, then finished or failed. Every call runs in a session of that person, under the core's rules.
- **The broker** (`model_door.py`, contract `shared/contracts/inference.v1`). A model call is one signed request to the credential broker. The person's key, the
  purposes they agreed to and their budget are the broker's; the agent sees the reply, the cost or a refusal.

## The files

| File | What it does |
|---|---|
| `__main__.py` | runs the API with the agent beside it |
| `start.py` | who the agent works for, and its threads for each person |
| `core_door.py` | one person's tool calls and reads |
| `written.py` | when a queue is read again: after a record of its kind was written, and at least once a minute |
| `model_door.py` | the signed model request, its streamed answer and its refusals |
| `model_loop.py` | one harness turn, from this repository's agent harness |
| `model_loop.py` | the model's turns over the brain's tools, for a person: a change is a proposal shown to them, a task that stops early is reminded |
| `model_loop.py` | the step's turns: ask the model, run the tool, give back, until done, within turns and cents; no person waits on it |
| `answers.py` | what of the brain a model is shown, and which model connection a person chose for a role |
| `live_notes.py` | live meeting notes |
| `research.py` | a web update of a page |
| `chat.py` | a chat reply, and Brain mode, where a change is proposed and never made |
| `tasks.py` | a package's task, started by the person's signed request |
| `assignment.py` | what a task may read and write; each write is read back after the commit |

## When a task's model errs

A task has nobody to ask, so the loop answers the model itself:

- a call that came to nothing (no such tool, no answer, an answer over 16,000 characters, a write to a record it has not read, a wrong
  receipt) goes back to it with what it may do. Nothing was saved, and nothing of a long answer counts as read. The thirteenth such call
  stops the task;
- a record's body alone counts as read. Only when the body of the job, its subject or the instruction, or the rules, is too long does the
  task stop;
- a task that saved nothing may end with `No change: ` and a reason, unless a change was tried and not made. A read that failed is no such
  try;
- a turn that ends before the receipt is saved is asked to go on, twice at most.

What the person may not do stays refused, and a change that cannot be read back stops the task. Each stop has a code of its own, in the
log and on the job, with a sentence for the person and what the model cost (`tasks.py`, `STOPPED`). Neither holds the text of a record.

## Settings

| Name | Default | What it does |
|---|---|---|
| `LIVE_AGENT_PEOPLE` | empty: the agent is off | the person ids it works for, separated by spaces; never the operator. Needs `BRAIN_OPERATOR`: the API refuses to start without it |

It also needs what the API needs, the worker (`BRAIN_OPERATOR`, and the core setting `worker_on`), the broker's address
and the core's signing key for it (`BRAIN_BROKER_URL`, `BRAIN_BROKER_SIGNING_KEY`). In the chart the setting is
`api.liveAgentPeople`, one person id. A person still has to connect a model and agree to each use of it.

## Run it

    LIVE_AGENT_PEOPLE=<person id> python3 -m core.api.agent      # from brain/, with the API's own settings

The image's `api` role does the same when `LIVE_AGENT_PEOPLE` is set (`shared/deploy/run/entry`).

## Where model_loop.py comes from

`model_loop.py` is taken from `core/agent/llm/ports.py`, a file this repository held before 0.15, under the same Apache License 2.0; the file says
what was changed. The rest of that harness (mounts, git, commits) is not used here and is not copied.
