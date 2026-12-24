# lifecycle/meet_respawn

Google Meet refuses some guest bots outright, and the refusal sticks to the pod. So a guest bot that fails
before the waiting room is not the meeting's end: the meeting stays `joining` and a new pod joins the same
meeting, with a new session and a new workload, signed-in with a company bot account where the owner's rule
says so. Only a guest first bot starts this.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `policy.py` | how many pods, the waits between them, and the rule after a guest's failure |
| `block.py` | the `meet_respawn` block on the meeting: its shape, its states, and what others read off it |
| `decision.py` | on a bot's terminal: schedule a new pod, or let the terminal apply |

The pods that are due are started by `bots/spawn/respawn_sweep.py`.

A signed-in pod is the last one: refused, it ends the meeting. When no bot account is free, the pod joins as a
guest, and if that guest fails too the meeting's reason names the busy pool. A request that named
`bot_account: "none"` keeps guest pods. The stop cancels a block that waits. Whatever ends the meeting closes
the block.

The block stays on the row: no answer, list, shared view or webhook carries it (`meeting/record/projection.py`).
