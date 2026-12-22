# worker.v1 · the stream, as the worker reads it in process

These are Python calls inside brain-api, made by its worker thread (core/api/worker.py). None is a route, and nothing outside the
process can call them. Each runs as its caller, so it reads only what that caller may see.

## flow (core/api/flow.py)

| Call | Answers |
|---|---|
| `flow.mark(caller)` | `(h, t)`. `h` is a position in the stream, as digits: the snapshot's xmin at the call, the same for every caller (`core_stream_mark`). Every transaction below `h` has ended. `t` is the time of the call, in ISO 8601. |
| `flow.window(caller, lo, hi, t, after, nodes, lim)` | The facts written by transactions in `[lo, hi)`, with an id above `after`, on the nodes listed (on every node when `nodes` is empty), that `caller` may see. Oldest first, at most `lim`, from 1 to 1000 (`core_stream`). `t` is passed on and not read (19-fact-tx.sql). |
| `flow.top(caller, lo, lim)` | `(h, t, more)`. `h` is the top of a window from `lo` with about `lim` facts below it (`lim` at most 1000), never above the `h` that `mark` would answer now. The facts of one transaction are never split. `more` is true when `h` is below that `h`. Positions only, never a fact (`core_stream_top`, 45-stream-top.sql). |

A reader goes window by window: each window's `lo` is the last one's `h`. When fewer than `lim` facts lie after `lo`, `top` answers
the same `h` as `mark`.
