# stream

The change stream as the API reads it: the listener, its leader, its wake-ups and the reading of changes.

- `changes.py` Following what changed: the change stream, read by position (core/sql/reading/stream-read.sql).
- `leader.py` Who leads: the one process of a brain that holds the leader lock, and so runs the worker and keeps the stream (stream/leader.py).
- `listener.py` The change listener: one session of its own per process, which looks at the stream four times a second.
- `wake.py` Who wakes: the readers that wait for changes, and whoever follows them in this process.
