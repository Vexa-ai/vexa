# k8s

A workload as a bare Kubernetes Pod, over the API server.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `backend.py` | a workload as one Pod that is never restarted: its manifest, its Secret, and the calls to the API server |
| `bot_keys.py` | the operator's list of trusted bundle keys, mounted over the bot image's own; the other backends mount none |
| `placement.py` | where a profile's Pods are placed, read from the runtime's settings: node selector, tolerations, priority class, pull secrets, soft preferences |
