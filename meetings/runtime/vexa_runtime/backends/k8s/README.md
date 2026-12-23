# k8s

A workload as a bare Kubernetes Pod, over the API server.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `affinity.py` | soft preferences as preferred affinity terms; none can keep a Pod from being scheduled |
| `api_server.py` | the API-server client: the only file that speaks to the cluster |
| `backend.py` | starts, finds, observes, stops and removes one Pod per workload |
| `bot_keys.py` | the operator's list of trusted bundle keys, mounted over the bot image's own |
| `placement.py` | where a profile's Pods are placed: node selector, tolerations, priority class, pull secrets |
| `placement_settings.py` | reads and checks one placement setting, so a bad value stops the start and not a meeting |
| `pod.py` | the complete Pod manifest for one workload |
| `secrets.py` | what reaches a Pod as a Secret or a trusted file |
