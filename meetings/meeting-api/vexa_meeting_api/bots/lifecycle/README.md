# lifecycle

A meeting's status, moved only by evidence: an event the bot reports (lifecycle.v1), or the runtime's word that the
bot's workload is gone. This folder takes that evidence, checks each move against one table, writes the result to the
meeting row and tells everyone who follows it.

## The machine

```
<new>              -> joining
joining            -> awaiting_admission | active | needs_help | failed
awaiting_admission -> active | needs_help | failed
needs_help         -> awaiting_admission | active | failed
active             -> completed | failed
completed, failed     never left
```

The table is in `status.py`. The meeting row has two more statuses, which the bot never reports: `requested` before
`joining`, and `stopping` after a person asked the bot to leave.

- `completed` records why the run ended. `failed` also records the stage reached, taken from the status the record
  was in, never from the bot's own word. A stop the person asked for wins over any reason the run reported.
- `needs_help` asks for a person and is not a stage. A run that fails from it reached `awaiting_admission` only if it
  ever reported it, else `joining`. Why it asked stays on that move in `data.status_transition`; the end overwrites
  `data.reason`. Everywhere else it counts as not yet in the meeting: a stop deletes the bot at once, and a dead
  workload fails the meeting.
- `data.status_transition` has one entry per move: from, to, time, whose time it is, source, and the reasons known then.

## Files

| File | What it does |
|---|---|
| `status.py` | the statuses, the reasons, the stages, and the table of legal moves |
| `record.py` | what the machine knows of one bot session, and the store that keeps the records |
| `sink.py` | applies one event to a record, or refuses it |
| `receiver.py` | `conforms`: a body checked against the lifecycle.v1 schema |
| `callbacks/` | the two doors status arrives on, and the one entry both drive |
| `stop/` | `DELETE /bots/...`: ask the bot to leave, then make sure it is gone |
| `reconcile/` | sweeps that guarantee a meeting reaches an end |
| `meet_respawn/` | Google Meet refused the knock: when to join again from a new pod |
| `join_evidence/` | why a bot did not get in |
| `reconfigure.py` | `PUT /bots/.../config`: change the language of a running bot |
| `occurrence.py` | whether a calendar occurrence may be sent a bot again |
| `status_webhook.py` | the `meeting.status_change` envelope and the typed events beside it |
| `system_status.py` | status writes outside the machine, told to the operator |
| `provenance.py` | which services a run used, as facts that name no person |
| `recording_fault.py` | recording was on and nothing was recorded: the kind and the cause, bounded |
| `transcript_gaps.py` | audio the bot captured and never transcribed, bounded and counted |
| `audio_levels.py` | how loud a call was: numbers only, bounded, unknown keys refused |

Read `status.py` first, then `sink.py`, `callbacks/apply.py`, `stop/router.py` and `reconcile/`.
