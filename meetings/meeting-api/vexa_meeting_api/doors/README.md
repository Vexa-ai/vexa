# doors

The checks at the service's boundary: who may come in, and which text may go out.

Each folder here is imported through its own door: `from vexa_meeting_api.doors import <folder>`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `inbound/` | who is calling, and may they: every check at the service's doors |
| `outbound/` | text as it may leave the service, in an answer, a webhook or a log line |
