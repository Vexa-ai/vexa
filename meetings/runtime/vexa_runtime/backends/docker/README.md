# docker

A workload as a Docker container, over the engine's socket API.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `backend.py` | a workload as one container: its create body, its network, its image, and the calls to the engine |
