# meeting-api: doubles

What stands in for the world in the tests, when more than one test needs it. The service never imports
this folder. A stand-in for one port sits beside that port (`fakes.py`, `fakes/`).

| file | what it gives |
|---|---|
| `attached_loops.py` | the production loops, started over the parts a test has |
| `bundle_goldens.py` | makes the golden files of the meeting-bundle contract |
| `places.py` | where files lie, for a test that reads one |
| `postgres.py` | a real Postgres for the tests that need one (`MEETING_API_TEST_DATABASE_URL`) |
| `public_api_contract.py` | checks an answer against the sealed public API |
| `pytest_fixtures.py` | the fixtures `conftest.py` hands to every test |
| `signed_entry.py` | a bot's signed entry on the transcript stream |
| `signed_hot.vectors.json` | signed hot-bot rollouts, good and bad |
| `webhook_wire_scenario.py` | one fixed run of a meeting, and every webhook body it sends |
| `fixtures/` | data files, with [a page of their own](fixtures/README.md) |
