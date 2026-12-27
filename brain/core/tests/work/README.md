# work

Work is done once, within its bounds, and says who did it. The rules are in [`core/sql/work`](../../sql/work/README.md).

- `agent_session.py`: an agent's session is its own, and names only a record it sees
- `claim_order.py`: what is urgent is claimed first, the rest in order
- `in_order.py`: work with the same order is done one after the other, and a claimer renews its lease
- `job_lease.py`: what a session writes while it works on a job says so
- `lease_guard.py`: a session that worked on a job does not change what a setup guards
- `meters.py`: usage counts exactly to the limit with 64 callers at once
- `claims.py`: work is claimed once, and a long history does not slow a claim
- `release.py`: whoever claimed an item can give it back
- `run_worker.py`: the worker itself: an event and a slot run once, after a restart, beside another process, and after one that died
- `nothing_lost.py`: no work that was due is lost without a word: a schedule around an install or a lock, an event behind a lock, a place behind a thousand others
- `restored.py`: a brain restored from a copy onto another server takes none of its history for news (run by a script with two servers)
- `restored_race.py`: a fact committed while the worker asks whether the brain was restored is not taken for the copy's
- `events_queue.py`: an outside event delivered twice stays one, a dead worker's lease is given again, and the fill of their tables agrees with the facts
- `runs.py`: a run is started once, adds nothing to the records, and is let go only after the term an operator set
- `setup_runs.py`: the worker writes down a run on an automation that only its setup holds
- `one_setup_reload.py`: a running worker sees a release that changes only what the Setup holds, and nothing at rest, whether the package keeps one Setup or not
- `worker.py`: the worker has an identity of its own, made at its first start
