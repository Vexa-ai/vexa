# record

A meeting as a row in a person's list: planned, annotated, read and deleted.

| File | What it holds |
|---|---|
| `router.py` | the routes for the lists, one meeting, what is noted on it, who was there and its documents |
| `router_planned.py`, `planned.py`, `planned_time.py` | the routes for planned meetings; the changes to a planned meeting's row; whose time it has |
| `delete.py`, `account_erase.py` | deleting one meeting; erasing everything stored for an account. Both ask `retention/hold.py` first |
| `deleted_plans.py` | the dates of a calendar's events whose plan the person deleted, in Redis until they are over |
| `erase_speaker.py` | taking one person's words out of a finished meeting: the route, the order of the steps, who is told. The recording is cut by `outputs/silence` |
| `erase_refused.py` | the same, by itself, after a meeting in whose chat somebody asked to be left out; the `refused-speakers` loop |
| `projection.py` | what a stored row looks like to each reader, and the order and size of a list |
| `row_selection.py`, `meeting_link.py` | which row a write by platform and native id is for; a meeting link as those two |
| `room_plan.py`, `retained_context.py`, `docs.py` | a room's planned call; who was in the meeting; the linked documents |
| `status_publish.py` | tells a person's open lists that a status changed |
| `sql_list.py`, `sql_planned.py`, `sql_annotate.py`, `sql_delete.py` | the rows over the tables |
| `fakes.py` | the same rows in memory, for tests |

Every answer that holds a stored row goes through `projection.py`: it decides which keys a reader who is not the
owner may see, and it withholds any key named like a credential from everybody.
