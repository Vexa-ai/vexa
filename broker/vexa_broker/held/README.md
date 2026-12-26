# held: keys another service keeps here.

A service that needs a key as it is, not a call, still does not keep it: it lists, reads and writes it here, and a launched program opens one key once, with a ticket.

| File | What it holds |
|---|---|
| `door.py` | list, read, write, state, and the ticket for one launch; `broker/contracts/held-connections.v1` |
