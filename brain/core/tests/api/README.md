# The API's tests

One folder for each folder of [`core/api`](../../api/README.md), one file for each subject: `records/test_apply.py` is about
`core/api/records/apply.py`. A test is a script: it prints a line for each thing it looked at and exits with 1 when one is wrong.

| What | Where |
|---|---|
| tests of one part | `connections/` `language/` `mcp/` `records/` `request/` `runs/` `server/` `signin/` `tools/` |
| tests of the whole | `test_folders.py`: which folder may use which; `test_ports.py`: what the API asks of the services outside it; `test_migrated.py`: what the migrate job leaves is what the API starts on |
| `stand_in.py` | an object that answers in place of the API's own functions |
| `listen_standin.py` | a change listener that never opens a connection |
| `client.py`, one folder up | a caller over HTTP, and the counting of what was looked at |

## Without a database

From the folder `brain/`:

```
python3 core/tests/api/run.py                  # all of them, a few seconds
python3 core/tests/api/run.py records signin   # the ones whose path holds one of these words
python3 core/tests/api/records/test_apply.py   # one, with all it prints
```

A service outside the API (the broker, the sign-in provider, the open web, the database) is asked through `core/api/ports.py`. A test
puts one of `core/tests/doubles.py` there with `ports.instead(...)`, so it opens no connection.

## With a running API

The tests that `run.py` names in `NEEDS_API` write to a running API and its database. `core/tests/stand-up.sh` starts both
([how](../../api/README.md)); then run the test's file as above. Never point them at a database with records that matter: they write.
