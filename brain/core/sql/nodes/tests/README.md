# tests of nodes

What would lose data if it failed. The rules are in [`nodes`](../README.md). Both are tried on a database with `tables`, `nodes` and `access`, which are loaded as one, and nothing that comes after them.

- `nodes.py`, on the story in `nodes.txt`: every change leaves who, when and the text before it; what lies in what; a name leads to one **Node**; a write that is sent again is done once; which **Setting** holds; who can still act; what is only tried does not stay
- `nesting.py`: what lies in what is exactly what the links say, when many write at once and when **Nodes** go
- `acting.py`: how both act, and what `inside` must hold, worked out from the links alone

Who may do a thing is tried in [`access`](../../access/README.md), which gives the **Rights**.
