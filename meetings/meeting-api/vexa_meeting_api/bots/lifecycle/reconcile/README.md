# lifecycle/reconcile

Sweeps and one callback path that guarantee a meeting reaches an end when its bot cannot say so
itself. Every end is posted to the bot's own lifecycle callback (lifecycle.v1), never written
past it.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `stopping.py` | a meeting left in `stopping`: remove the workload, complete it |
| `nonterminal.py` | any meeting hung before its end whose bot is gone |
| `unstarted.py` | `requested` meetings that never got a bot: counted, ended only on the operator's switch |
| `workloads_left.py` | workloads a new start could not delete: delete them |
| `dead_workload.py` | the runtime said a workload ended: end its meeting |
| `workload_probe.py` | what the runtime says about a workload: alive, gone, not known |
| `untracked.py` | a workload the runtime does not know: bounded wait, then fail with the evidence |
| `stage.py` | which end a meeting gets for the stage it was left in; the stage sets, held once |

## What counts as evidence

| Runtime's answer | A bot in the meeting or on its way in | A bot asked to leave |
|---|---|---|
| ended | end the meeting | end the meeting |
| running | leave it | delete the workload, then end the meeting |
| not known | wait, then `failed` with the evidence | the same, with the short grace |
| no answer | leave it | ask again on the next sweep |

A meeting whose row names no workload is ended on its grace alone: nothing can be left running.
