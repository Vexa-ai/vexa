# spec

The caller's part of a workload: its shapes, which env keys it may carry, its mounts, and a name every backend
accepts. What only the Runtime decides never comes from a spec. Imports nothing of the Runtime's.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `env.py` | what a caller may say in a spec's env, and what only the runtime sets |
| `mounts.py` | the workspace folders a workload may see, checked against the runtime's own store |
| `names.py` | a workload id made safe to be part of a container, Pod or file name |
| `shapes.py` | the runtime.v1 shapes as Pydantic models |
