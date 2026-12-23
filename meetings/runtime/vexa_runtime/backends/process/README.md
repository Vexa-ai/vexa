# process

A workload as a child process, for a single host without containers.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `backend.py` | a workload as a child process that leads its own process group |
| `identity.py` | who a child process runs as under a root runtime: its own uid and gid, its groups, a private HOME, no new privileges |
| `output.py` | each child's output: one log file per workload, and its tail in the runtime's own log the first time a child is seen to have crashed |
| `seccomp-userns.LICENSE.txt` | the licence of that profile |
| `seccomp-userns.json` | the seccomp profile a meeting bot's container runs under: Docker's default with one rule added, for the browser's sandbox |
| `userns.py` | take away a process's ability to create user namespaces, for good |
