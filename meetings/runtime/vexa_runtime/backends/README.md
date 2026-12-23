# backends

How a workload actually runs: three backends behind one port.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `docker/` | a workload as a Docker container, over the engine's socket API |
| `k8s/` | a workload as a bare Kubernetes Pod, over the API server |
| `port.py` | the Backend port: everything the lifecycle knows about how a workload runs |
| `process/` | a workload as a child process, for a single host without containers |
| `stop_grace.py` | how long a workload has to end by itself after it is asked to |
