# tests: meeting-api as a whole

Tests of the composed app and of the rules no single folder owns: the public API contract, health,
source checks, reads across accounts. A folder's own tests sit in its `tests/`.

`postgres/` runs the same rules on a real Postgres; its tests are skipped unless
`MEETING_API_TEST_DATABASE_URL` is set. They make and drop the same tables, so run them one after
another: on one database, two test processes at once fail each other.
