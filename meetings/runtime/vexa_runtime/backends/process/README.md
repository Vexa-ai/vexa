# process

A workload as a child process, for a single host without containers.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `backend.py` | a workload as a child process that leads its own process group |
| `errors.py` | why a child was not started |
| `homes.py` | a fresh private HOME for each child |
| `identity.py` | who a child runs as under a root runtime: never root, and with no new privileges |
| `ids.py` | which uid and gids a child gets |
| `output.py` | each child's output: one log file per workload, and its tail in the runtime's own log when a child crashed |
| `safe_fs.py` | root's filesystem work, which never follows a link |
| `seccomp-userns.LICENSE.txt` | the licence of that profile |
| `seccomp-userns.json` | the seccomp profile a meeting bot's container runs under: Docker's default with one rule added, for the browser's sandbox |
| `seccomp_flat.py` | that profile without Docker's conditions, for one architecture: the form a Kubernetes node's container runtime reads. Runs on its own: `python3 seccomp_flat.py flat <file> amd64` |
| `userns.py` | takes away a process's ability to create user namespaces, for good |
