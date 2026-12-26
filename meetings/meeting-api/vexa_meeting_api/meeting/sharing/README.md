# sharing

Who else may read a meeting: the owner's list, share links, and the workspace the meeting is bound to.

| File | What it holds |
|---|---|
| `router.py` | the routes |
| `access_list.py` | who a meeting is shared with, and the owner's edits to that list |
| `grant.py` | a share link: how it is made, how its secret is hashed, why one is refused |
| `invite_mail.py` | what the mail service is asked to send |
| `reader_directory.py` | what identity knows about a person: their verified address, and the workspaces they may write to (for calendar sync) |
| `sql.py`, `fakes.py` | the store over the tables, and in memory for tests |

A link's secret is shown once, when it is made; the row holds its hash.
