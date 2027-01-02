# tests

The whole **Brain** tried at once: the API as it starts at work, on a real database, asked over the network. Tests of one folder alone lie in that folder, in `tests/`.
[`run`](run) starts them all.

- **Concern:** to find what goes wrong only when all the parts are there.
- **Without it:** each folder could be right by itself, and Boris would still be the first to read what is Anna's.
- **With the others:** it starts [sql](../sql/README.md) and [api](../api/README.md) as they are, takes invented **Brains** from [`core/sql/access/tests`](../sql/access/tests). Whoever releases starts `run`, which
  starts the tests of every other folder too.
- **Tried alone:** it is the trial of the whole, so the core itself is never stood in for. Other services are: who proved to be whom is said by [`brain.py`](brain.py), and some tests put up a **Broker**, a model and an **Agent** of their own. What needs real **Packages** is
  skipped when none are named.

A test is written only where a fault would lose data or money, let somebody see what is not theirs, or stop people.

| Folder | What it tries |
|---|---|
| [`whole`](whole) | From a request to the row and back, on an empty **Brain**: the cases of a real day. And: a **Brain** that took every step has the same database as a new one |
| [`stranger`](stranger) | Somebody without any **Right** tries every address, **Tool** and function, and gets nothing, not even that the **Node** is there |
| [`every-way`](every-way) | **Brains** invented by [`core/sql/access/tests`](../sql/access/tests): by every way in, everybody opens, finds and counts just what the database says when it is asked itself, and again after each change |
| [`many-at-once`](many-at-once) | Many people and two copies of the API at one time: nothing answered is lost, nothing is done twice |

[`brain.py`](brain.py) makes what they try: a **Brain** for one test, and people who signed in to it. It is not in the image that is released.

How fast it is, and with how many people, [`shared/load`](../../shared/load/README.md) measures.

## Starting them

On a Linux machine with Docker: they need it, or a PostgreSQL that holds nothing of worth.

```
core/tests/run                             all
core/tests/run --without-database          those that need no database, and no Docker
core/tests/run --only core/sql/access      what lies there
core/tests/run --only core/tests/whole/a_day.py

BRAIN_PACKAGES=<folder of now> BRAIN_PACKAGES_BEFORE=<folder of those that ran last> \
  core/tests/run --only core/tests/whole/packages_over_older.py       before new Packages are joined: do they go in over the older ones
```

`run` makes one PostgreSQL in memory, called `brain-trial-tests-<mark>` ([boxes](../../shared/deploy/proofs/boxes)), starts each file as a program of its own, many side by side, and takes the server away at the end. Each file makes the databases it needs, under names of
its own. It says of each file `held`, `failed` or `skipped`. What is skipped proved nothing, so then `run` does not end with 0.

It finds the tests by itself: every program in a folder `tests`, and in the four folders above. A file there that is no test and that no test takes is a failure: it would look like a test and never be
run. The tests of [`core/move`](../move/README.md) make servers of their own and are started by hand; those of [`edge`](../../edge/README.md) need caddy.

## Writing one

```python
from core.tests import brain

with brain.whole("a_day") as here:                       # a database, keys, and the API; copies=2 starts two
    anna, eve = here.sign_in("Anna"), here.sign_in("Eve")
    id = anna.makes(title="What we agreed")              # through edge's door, as a browser asks
    assert eve.reads(id).status == 404
    here.owner.execute("SELECT rev FROM node WHERE id = %s", (id,))      # past every wall: the row itself
```

- Nobody signs in at a real service: `brain.py` says who was proved, and from there on it is the code of `core/api/signin`. It has only the keys of the **Brain** it just made, so it opens no other. The
  API itself has no address that makes an **Account** for a test.
- A test that is refused says by which status and which word. Any other refusal is a failure: else a function that is gone would look like a closed door.
- `stranger` asks everything twice, with a **Node** that is there and with one that never was, and compares. An address or a function that is added is tried from then on without a line here; an
  address that takes a **Node** in its body or behind the question mark needs a line in `BODIES` or `QUESTIONS`.
- A fault that happened in work gets a test named for what went wrong. Its first lines say when it was and what people saw of it, and it must have failed before the change that mended it.
- Names are made up, and no text is copied from work.

## Not tried here

- By every way in: a **Package** and the **Brain**'s own keys, for they come from inside; and who sees what by the key of a job at `/mcp`, which needs a **Package** that says what the job is. `every-way` asks such a
  key only what it opens. [`core/sql/access/tests`](../sql/access/tests) asks the database about both.
- Going on after a restore: [`shared/deploy/run`](../../shared/deploy/README.md) restores and looks at the result.
- A payment, and a model that answers: they are outside services.
