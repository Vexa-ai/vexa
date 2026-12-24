# meeting

The meeting itself: its row and tables, who may read it, its bundle as a file, and the room of a call.

Each folder here is imported through its own door: `from vexa_meeting_api.meeting import <folder>`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `calls/` | a Vexa call: a meeting on the deployment's own LiveKit server, with a hidden listener that transcribes each participant |
| `record/` | the meeting as a row a person lists, plans, annotates and deletes |
| `retention/` | how long a meeting is kept: ages after which it is erased, and legal holds that forbid it |
| `sharing/` | who else may read a meeting: share links, the list of readers, and the workspace a meeting is bound to |
| `tables/` | the tables a meeting lives in, and the words for the state of a row |
