# read_log

Who read which meeting, transcript or recording, and when. Off unless `READ_LOG_ENABLED` is on.

A route that shows a meeting calls `note_read(request, how, What(meeting_id))` after it has decided that the caller
may read, and before it answers. That is `record_read(who, how, what, when)` for the caller of the request, now. A row
holds numbers and one word for the way of reading: no text of the meeting, no search words, no names, no credential.

A way of reading marked `only_with_row` (a bot's raw copy of a meeting) is refused when there is no row, also with the log
off.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `record.py` | `record_read`, the ways of reading, and what happens when a row cannot be written |
| `windows.py` | which requests are pieces of one read, so that a live stream or a file read in ranges is one row |
| `sql.py` | the rows in Postgres: add, search, remove those past their age |
| `router.py` | `GET /read-log`, for an instance admin and for the owner of a workspace |
| `fakes.py` | the rows in memory |

The table and the triggers that refuse to change a row are identity's schema step
([`MIGRATION-0015-read-log.md`](../../../../identity/vexa_identity/schema/MIGRATION-0015-read-log.md)). No route adds,
changes or removes a row. Rows past their age are removed by the loop `read-log-expiry`.

A new route that shows a meeting, a transcript or a recording needs the call, and a case in
`tests/test_every_reader.py`.

## Tests

`tests/` proves that each reader writes one row and a refused read none, what strict changes, that pieces share a row, and
who may search. `../../../tests/postgres/test_read_log.py` runs the same rows on a real Postgres.
