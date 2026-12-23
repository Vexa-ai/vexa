# spec

The caller's part of a workload: its shapes, which env keys it may carry, and a name every backend
accepts. What only the Runtime decides never comes from a spec. Imports nothing of the Runtime's.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `env.py` | what a caller may say in a spec's env, what only the runtime sets, and a workload id made safe as a name |
| `mounts.py` | the workspace folders a workload may see, checked against the runtime's own store |
| `shapes.py` | the runtime.v1 shapes as Pydantic models |
