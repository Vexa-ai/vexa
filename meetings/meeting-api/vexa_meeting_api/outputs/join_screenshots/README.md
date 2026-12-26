# join_screenshots

A bot whose join fails uploads one PNG of the screen it was refused on, before its pod is gone, and
names the stored key in its last status report. One picture per bot session, kept until the meeting
is erased.

## Files

| File | Why it exists |
|---|---|
| `router.py` | `POST /internal/join-evidence/screenshot`, and nothing else |
| `upload.py` | the flow: a PNG within the limit, for a known session of the token's meeting, stored |
| `keys.py` | where a screenshot lives: `join-evidence/<meeting_id>/<session_uid>.png` |
| `deletion.py` | what erasing a meeting removes |
| `errors.py` | one class per refusal: 422, 413, 415, 404 |

Ports and stand-ins are `recordings`'s (`RecordingRepo`, `Storage` and their fakes): a
screenshot lives in the same object store, in its own keyspace.

Nothing in the service expires these objects; the bucket's own rules touch only incomplete uploads
and old versions.
