# doubles

What stands in for the outside when the installer, or a package, is run alone (`../alone.py`). Nothing in `pkg/` needs this folder.

| File | Stands in for |
|---|---|
| [`brain.py`](brain.py) | the brain in use: runs a tool, gives a record back |
| [`releases.py`](releases.py) | the brain that takes releases: says what would change, writes it, keeps each release |
| [`outside.py`](outside.py) | the services a package calls: a written answer for each call |
| [`page_reader.py`](page_reader.py) | the page: works out what a View's read answers for one record |
| [`page_server.py`](page_server.py) | the brain's web address, for a look at the page in a browser |

The stand-in does not decide who may see a record. Only the database does, so rights are proved on a real one
([`../../packages/tests/`](../../packages/tests/README.md)).
