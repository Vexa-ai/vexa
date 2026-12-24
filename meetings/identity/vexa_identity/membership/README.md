# membership

Who belongs where: organisations, workspaces and rooms, and the account a workspace's worker runs as.

Identity is the one writer of these rows.

| File | Why it exists |
|---|---|
| `doors.py` | a user's membership index: the list of workspaces kept on the account, for listing them fast |
| `leave.py` | the account is deleted: its places, and the invitations it sent or was named in, go too |
| `orgs.py` | the org of one an individual account may have, removed with the account |
| `principals.py` | the account a workspace's worker runs as |
| `tests/` | the tests of this folder |
| `workspace_registry.py` | workspaces, rooms, members and invites: who may enter what |
