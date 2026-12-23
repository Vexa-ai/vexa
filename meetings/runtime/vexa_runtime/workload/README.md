# workload

A workload's life: its states, the Runtime that moves it through them, where it is recorded, its limits
and the events it sends. Knows nothing of how a workload actually runs.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `clock.py` | the passage of time, as a port |
| `events.py` | delivery of RuntimeEvents to a workload's `callbackUrl` |
| `limits.py` | stops a workload that has been idle, or alive, longer than its spec or its profile allows |
| `runtime.py` | moves one workload through its states and tells the caller about each move |
| `store.py` | where each workload's spec and status are kept, so the runtime can list them and so they survive a restart |
