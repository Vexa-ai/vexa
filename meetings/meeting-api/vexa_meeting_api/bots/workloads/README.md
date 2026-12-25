# workloads

The runtime, as this service asks it: start, look at and remove one workload (runtime.v1).

Every folder of `bots` that starts or stops anything goes through here.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `errors.py` | why the runtime did not start or remove a workload, one class per answer |
| `fakes.py` | `RuntimeClient`, the stand-in side: it records what it was asked and answers as a runtime would |
| `http.py` | `RuntimeClient` over HTTP (runtime.v1) |
| `ports.py` | the runtime that starts, probes and removes a bot's workload (runtime.v1) |
