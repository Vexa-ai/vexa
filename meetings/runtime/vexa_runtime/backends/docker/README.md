# docker

A workload as a Docker container, over the engine's socket API.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `backend.py` | starts, finds, observes, stops and removes one container per workload |
| `container.py` | the create body of one container, and its name |
| `engine.py` | the Docker socket API: the only file that speaks to the engine |
| `images.py` | makes sure an image is on the host before create, which never pulls |
| `networks.py` | the network a container joins, and which containers belong to this stack |
