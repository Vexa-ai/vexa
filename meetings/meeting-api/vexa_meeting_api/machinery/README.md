# machinery

Tools that hold no meeting rule.

Each folder here is imported through its own door: `from vexa_meeting_api.machinery import <folder>`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `infra/` | plain machinery with no meeting in it |
| `read_log/` | who read which meeting, transcript or recording, and when. It decides nothing about a meeting; it looks up its owner and workspace for the row |
