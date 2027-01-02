# load

Whether a new version of the **Brain** is ready for people, tried on one full of made-up data: as quick with many of them, and with the same answers as the one before.

- **Concern:** trying a whole **Brain** that is full of data, before people move to it.
- **Without it:** people would be the first to meet a page that became slow, or an answer that became another.
- **With the others:** it takes the trees it is given, makes an image of each, asks the API over HTTP and writes by [postgres](../postgres/README.md). Nobody asks it: a person starts it.
- **Tried alone:** it brings its own PostgreSQL and API, in containers with no way out. Whether the comparison sees what it must is tried without them, by [tests/same_test.py](tests/same_test.py).

## A thousand people at once

Before a new version goes out, `how-quick` starts it aside, fills it with a thousand made-up people, and lets them all work:

```
Anna opens a list     95 of 100 answers within its bound      fine
Boris writes a note   a new version made it twice as slow     said, with the statement that took longest
```

Most of the made-up people see few records, some see very many, and one record was changed 5,000 times. That unevenness is what finds the slow places.

## Two versions, one question

Before people's data moves to another version, `same-answer` makes the same small company in both, asks both the same, and shows every answer that differs: somebody sees or may do something else, the content
is another, or only the sentence of a refusal is.

## The files

- [how-quick](how-quick), [same-answer](same-answer): **the two commands**.
- [brain.py](brain.py): **a Brain for an hour**: PostgreSQL and the API of a tree, in containers with no way out, called `brain-trial-load-<mark>` and something behind it ([boxes](../deploy/proofs/boxes)).
- [writer.py](writer.py): how made-up data comes into it. [keys.py](keys.py): the keys people ask with. [asked.py](asked.py): one question and its answer.
- [examples/probe/](examples/probe/package.py): a small **Package** that both install, with its one page in `examples/probe/pages/`.
- [measured/](measured/README.md): **how quick**: what is asked and written, the bounds, the data, the crowd.
- [answers/](answers/README.md): **the same answers**: the small company, what both are asked, and what differs.
- [tests/same_test.py](tests/same_test.py): that the comparison sees what it must. It starts nothing.

## What always holds

- **All data is made up**, and neither command takes the address of a **Brain**, so a live one cannot be loaded by mistake.
- **Nothing gets out**: the containers have no network but each other. Everything is taken away at the end, and after six hours in any case.
- **What was slow once is a line there for good.** A release that is quicker lowers the bound.
- **A slow answer cannot hide.** A request begins when it is due, whether or not the ones before have ended, and its time counts from then. An answer that is no success is a failure, however quick.
- **The machine is part of a figure.** The time of one fixed calculation stands beside the figures (`yardstick`), and how many programs wanted to run (`busy`). A write does not wait for the disk here.
- **A Brain of version 1.6** is filled, moved as people move it, and then asked. Only what both can say is compared: no **Tools**, no installs, and of a refusal only that it is one.
- **Not measured**: the **Edge**, the **Broker**, what **Automations** do beside the people, two APIs on one database, two installs at once.

## Doors

Two commands. They need Docker, and nothing else of the machine.

| Command | Takes | Gives |
|---|---|---|
| `how-quick <tree>` | `--people <n>`, 1000 by default, 10000 for a **Brain** as big as the live one; `--only many-people` or `one-write`; `--out <file>` | how long each kind of request took: half of them, 95 and 99 of 100, and the slowest; and for each kind of write, how many statements and which took longest |
| `same-answer <old tree> <new tree>` | `--only database`, `api` or `installer`: that part alone from the new tree; `--meant <file>`: the differences that are wanted, each with why | every question whose answer differs |

`<tree>` is the folder `brain` of a checkout. The file of `--out` is JSON:

```
{"tree": <commit, with a + when something is not committed>, "size": {…}, "machine": {"yardstick": ms, "busy": n},
 "times": {<kind>: {"half": ms, "p95": ms, "p99": ms, "most": ms, "count": n, "bound": ms, "failed": n, "ok": true}},
 "statements": {<kind of write>: {"of_each": n, "slowest": [{"ms": ms, "calls": n, "statement": text}]}}}
```

Exit 0: all within the bounds. 1: something is slower, went wrong, or answers otherwise. 2: it could not start.
