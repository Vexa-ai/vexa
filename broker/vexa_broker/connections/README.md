# connections: what may be called, what the person agreed to, and the key for it.

"May this call be made for this person" has one answer in the broker.

| File | What it holds |
|---|---|
| `catalog.py` | the Connections, read from the core and kept fresh, and whether each is the one that was reviewed |
| `hook_specs.py` | the ways a sender may sign what it posts to a hook |
| `grants.py` | did the person agree, has it not ended; the keys kept for a Grant |
| `sensor_grants.py` | a person's leave for a sensor to read changes of one calendar |
