# profiles

What a kind of workload is given beyond its spec: an image or a command, labels, forwarded
settings, sizing, placement. All of it is data that every backend applies the same way.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `deployment.py` | this deployment's profiles: the meeting bots and the agent worker |
| `registry.py` | profile name → profile |
| `runnable.py` | the data a backend applies to run one kind of workload |
| `sizing.py` | CPU and memory for a profile, and for a meeting bot per platform, from the runtime's settings |
