# workload

A workload's life: the Runtime that moves it through its states, where it is recorded, its limits
and the events it sends. Knows nothing of how a workload actually runs.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `clock.py` | the passage of time, as a port |
| `errors.py` | every way the lifecycle refuses or fails, as a type a caller can catch |
| `events.py` | delivery of RuntimeEvents to a workload's `callbackUrl`, repeated until it is accepted |
| `exit_reason.py` | why a workload that ended by itself ended |
| `launch_record.py` | what a restarted runtime must know of a running workload, kept on the workload itself |
| `limits.py` | stops a workload that has been idle, or alive, longer than its spec or its profile allows, and removes finished ones |
| `runtime.py` | moves one workload through its states and tells the caller about each move |
| `store.py` | where each workload's spec and status are kept, so the runtime can list them |
