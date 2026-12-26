# scheduler

schedule.v1: an HTTP call kept until it is due, then fired; once or on a cron.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `dispatch.py` | firing one job: the HTTP request it carries |
| `jobs.py` | where jobs wait: a Redis sorted set scored by due time, a hash of jobs being executed, a history, and one key per idempotency key |
| `scheduler.py` | holds jobs and fires the due ones |
