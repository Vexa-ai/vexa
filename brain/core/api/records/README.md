# records

Reading and writing records over HTTP: open, find, count, write, follow changes, apply a release.

## Why it is here

The database holds records and decides about them, but speaks SQL. People, agents and packages speak HTTP. This folder is the
translation. The rules of access are the database's. One is judged here as well, before the database is asked: what a person who came in by
open sign-in may share and file (`budget.py`). `write_rules.py` counts where the two answers differ, and the copy here goes when that
count has stayed at none.

## How it works

```
POST /v1/batch ──> batch.py ──> operations.py, one after another ──> one transaction ──> what was written
GET  /v1/find  ──> find.py  ──> the database ──> answer_size.py cuts it to the size asked for ──> records, and what was left out
```

For example, a package's new version is one `POST /v1/apply` with the digest of the difference somebody looked at. If the brain moved
since, the answer is 409 and nothing is written.

## The tree

```
records/
  README.md           this page
  above.py            What this folder asks of the folders above it
  answer_size.py      An answer cut to the bytes its caller asked for, always at the end of an entry
  apply.py            Apply: one manager says what records should exist; the difference is written in one transaction
  batch.py            A batch of operations written in one transaction, or tried and rolled back
  budget.py           How much a caller may write: an open person's day, and what a fenced session may not touch
  bytes.py            The bytes of files, and public records kept in memory until they change
  changes.py          Following what changed, and taking a piece of work from a queue
  erase.py            Erased people: their records answer as gone, and an ended record takes no write
  find.py             Find: records of a kind, in a declared order, narrowed by words and by a condition on their fields
  grouped_writes.py   Uses of a limit that arrive together are written together
  keys.py             A record's key in its key space, and the id that follows from it
  kinds.py            Kinds by number and by name, and the names packages declare for their links
  limit_rules.py      Which limits the core reads, the floor of each, and the check of a record against them; imports nothing
  limits.py           The operator's limits, kept as one record
  listener.py         The change listener: one per server
  nodes.py            One record or several, with their links and facts, read as the caller
  operations.py       What each operation of a batch does: node, edit, link, unlink, fact, end and unend
  releases.py         One or several releases of packages, looked at or put in force in one transaction
  requests.py         A request that is sent twice is written once: its id, and the answer kept for the second time
  sealing.py          Cursors and pages sealed with this process's key, so a caller cannot change what they name
  search.py           Search by words, walks along a kind of link, and lists in a declared order
  settings.py         The settings the operator's packages declare, read once and kept until they change
  signed.py           What a person signs with a key of their own, and the bytes behind a record: checked, and done as them
  tally.py            Counts and sums over linked records, grouped by a field or by time
  write_rules.py      The write rules that packages declare: what they let through the open fence, and where they differ from the core's own answer
  writers.py          Whose hand wrote a record, and whether its word counts for the operator or a group
  __init__.py         the folder is a package
```

## What always holds

- Several writes go together: all of them are done, or none.
- A request sent twice is answered once.
- A person is erased in one way (`erase.py`), whoever asked: their signature, their own delete, or the owner of a test person.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py records/      # no database
```
