# agent-jobs.v1 · a job from the core to the cloud agent, and its result back

A person asks for something in the brain, and a package's tool writes it down as a waiting record. The cloud agent
(`core/api/agent/`) finds the record, claims it, does it as that person and ends it, by the person's own tools. The agent keeps
no queue and no state: the record is the job, and its revision says who holds it.

`agent-jobs.schema.json` `$defs`: `job` (what the agent takes), `call` and `task_call` (what it calls), `answer` and
`transcript_page` (what it reads back), `activity`, `chat_binding`, `dispatch`, `proposed`, `action` and `profile` (what those
carry or point to) and `attest` (how a page asks). `golden/` holds examples of each, accepted and refused.

The agent also reads records with the core's `get_node` and `find`, which are not repeated here.

## The jobs

| Job | Record | Started by | Ends with |
|---|---|---|---|
| `live_notes` | `AgentJob`, role `meetings`, intent `listen` | following a call | `finish_agent_job`, `fail_agent_job` |
| `web_update` | `AgentJob`, role `web_research`, intent `update` | `request_web_update` | `save_web_update`, then the same two |
| `chat` | `ChatRequest` | `request_chat`, or `request_brain_chat` with a `binding` | `reply_chat`, then `finish_chat_request`; or `fail_chat_request` |
| `task` | the `queue` of an `action`, executor `cloud_mcp` | `dispatch_mcp_task` | the `finish` or `fail` tool of the `action` |

## Who asked

A live notes job is known by its id alone: the key `vexa_follow:<vexa_id>` in the key space of the meetings group. The agent
also checks that the meeting is active and its transcript is the person's.

Every other job is the person's own record and carries a `submission`, `<time>.<proof>`, that only the core can make:

- A signed-in page posts `attest` to `/v1/tool`. The core puts the submission in and runs the tool. A page may not send one.
- The proof is HMAC-SHA-256 with a key of the core over `session-submission-v1`, a zero byte and the JSON text of
  `[person, tool id, inputs, time]`, keys sorted and no spaces.
- The inputs are `about`, `prompt` (kept as `how`) and `request` for a web update; `thread`, `prompt`, `request` and, when there is
  one, `binding` for a chat; `job`, `rev`, `request` and `dispatch` for a task, `rev` being the revision before it was sent.
- The record's id is the person's key over the tool and `[about, request]`, `[thread, request]`, or for a task `[about]` with the
  tool named by `creator`. So a copy of a job is not that job.

The agent makes both again and leaves a job alone when either differs. The time in the submission is the job's `created` in
`inference.v1`; for live notes it is the record's `at`.

## The calls

1. **Claim** at the revision read. Another process that claimed first has moved the revision, and the core refuses the second.
2. **Report** while it works: `job_beat`, `chat_progress`, `chat_activity`, or the `report` tool of the `action`.
3. **Finish** or **fail**, with a line for the person in `next`.

Each call names the revision the call before it answered: `results[0].rev` of its `answer`. A task's tools take the same inputs
under the names its `action` gives; the action counts only when the operator wrote it and it is vouched for.

A chat turn with a `binding` makes no change. It ends with an `activity` that holds the `proposal` and its `proof`; the person
confirms it with a new chat request whose binding repeats it as `approve`.

A model is chosen by `profile`: the person's one record for the job's role, else their one for `default`. A web update looks for the
role `research`, and only when the person has neither that nor a `default` for the first role in the table above. For a task it is the first role of the list
`profiles` in its `action` that the person has a record for. No job, call or answer holds a key: `connection` is the id of a record.

## What the code does that a reader may not expect

- The job is `record` in a claim, finish or fail, and `job` in a report.
- `binding`, `dispatch` and `activity` are JSON texts inside a record, so the core cannot check their insides.
- The kinds, roles and tool names above are a package's, fixed in the agent's code. Only a task's come from a record.
- The agent leaves a job it does not accept waiting, and says nothing on the record.
- For live notes and web updates the agent does not itself check that a record is not ended: the core's list leaves ended ones out.
- After a failure between two calls the agent fails the job at the last revision it knows. When that has moved the call is
  refused, and the job stays claimed.

## Its tests

Each side is held to the examples without the other: `core/tests/api/runs/agent/test_agent_jobs_contract.py` for the agent and
`core/tests/api/tools/test_agent_jobs_contract.py` for the core. The tools themselves are declared by packages, which are not here.
