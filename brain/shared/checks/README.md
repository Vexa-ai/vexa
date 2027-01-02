# checks

One command says whether a change is sound, before anybody uses it.

- **Concern:** whether a change is sound.
- **Without it:** a fault that can be seen by reading would wait for a person who meets it.
- **With the others:** it reads the files of all parts and starts their tests. Nothing that runs leans on it; only the making of the image asks `sealed`.
- **Tried alone:** in a copy of the tree into which faults are put, one for each sort that a check looks for: each must be named ([tests/test_one_fault_each.py](tests/test_one_fault_each.py)). Else a check that has gone
  blind would look like one that found nothing.

Each folder and each file has one concern, and each rule stands once: [how it is written](../../README.md#how-it-is-written).

## Boris changes a line

Boris writes `core_acess` where `core_access` was meant. PostgreSQL would say so only when somebody asks just that question, and perhaps that is a customer. The command says it now:

```
shared/checks/check

ok    one-concern         0s  every file says what it is for (365 files read)
-     chart                   needs helm
FAIL  names               0s  shared/checks/names
      the code calls a function that is nowhere made
      | core/api/nodes/find.py:41 nothing in core/sql makes core_acess
```

What could not be looked at says so, as `chart` here: a check never passes because its tool is missing. A fault does not stop what comes after it, so one run shows everything.

It has four depths, and each does the one before it too:

| Command | What it adds | Needs |
|---|---|---|
| `check read` | what can be read from the files. A change to main waits for it: `brain-read` in [`parts`](../../../shared/checks/parts) | the packages of `core/api/requirements.txt`, the tools of `mistakes` ([`tools.txt`](tools.txt)), node |
| `check` | the tests that need no database | caddy, helm |
| `check full` | every test of the core on a real, empty PostgreSQL ([`core/tests/run`](../../core/tests/README.md)) | Docker, `libpq` 17 |
| `check release` | the image is built and starts | Docker |

A change goes to people on `PASS (release)`. Docker and tests run on a machine for tests, never on somebody's own.

## The files

| Check | What must hold | It also takes |
|---|---|---|
| [`examples`](examples) | every contract has examples, taken and refused; both sides run them, and so does what stands in for a side; each form that an address names is there | |
| [`sealed`](sealed) | no contract changed silently | `write`: a new mark after a change that was meant |
| [`made`](made) | what is made from something else says the same as what it is made from: addresses, and those that the installer asks for, the **Tools** that are always there, what edge lets through, what the API may ask of the database, the words of a refusal, settings, the rules of who may do what; and each number, word or list with «as in `<file>#<name>`» beside it, in the **Broker** too | `<part>`: only that one; `rights write`: the list of the links is written anew from `rules.sql` |
| [`places`](places) | every file in its folder, every door in the page of its folder, who leans on whom; and every folder has a page that says why it is there | |
| [`core-names-none`](core-names-none) | nothing here names a **Package** or a **Kind** of one | `--packages <folder>`: compares with what those declare |
| [`names`](names) | every function of the database that is called is made, for PostgreSQL itself looks only when it runs; and nothing is there without somebody who uses it | |
| [`own-code-only`](own-code-only) | the core runs only its own code, and each power stands in one place | |
| [`one-concern`](one-concern) | every file says at its top what it is for; tables, indexes, users of the database, walls and what the API may call stand each in their one file; each table says how long its rows stay, and somebody ends them | |
| [`one-place-for-rights`](one-place-for-rights) | who may do what is decided in [`rules.sql`](../../core/sql/access/rules.sql) alone. In the database no other file reads the lines the rules rest on, but two that decide nothing; none answers «yes» or why not, compares a **Right**, asks for itself by which way somebody came, puts two answers of the rules together, or asks whether somebody is a guest: each of these has a name there. A function that only gathers what they answer says so in a line over it, and their number is fixed. Nor is there a second way within `rules.sql`: what an answer is put together from is asked by those alone that are named here. In programs, the Broker's too, nobody keeps a list of their own of what a **Right** is, or says no by themselves; in the database `core_refuse` alone does. No **Right** is said for a single field: that is two **Nodes**, or an act | `--packages <folder>`: tells where they say in words alone that only a person does it. That refuses nothing |
| [`twice`](twice) | no list of words stands in two files of code, but for one that says «as in», which `made` holds; and a page that tells the number of a **Setting** tells the right one | |
| [`worked-out-once`](worked-out-once) | no two functions of the database work out the same: a long run of the same words, whatever the names in it. The same in other words it cannot see; that is for whoever reads, function by function | `<function>`: shows what it has in common with others |
| [`mistakes`](mistakes) | no more mistakes and dangerous code than `known.json` counts | |
| [`tools.txt`](tools.txt) | the tools of `mistakes`, each in its one version | |

[check](check) is the command, with the list of all of them at its top, and of what other folders try by themselves. [tree.py](tree.py) is what they share: which files are ours, and how a fault is said.

## The breaches we know of

[known.json](known.json) is the one list of what does not hold yet and is not mended: for each check what it finds, and how many times. What stands there is not told again. It only gets shorter:

- what is new is a fault, and no command adds it;
- what is mended and still stands there is a fault too, so it cannot come back unseen. `shared/checks/<name> freeze` takes it out;
- a check that learns to see more finds what was there before. Its list is taken out by hand and `freeze` writes it anew, as for a new check: whoever reads the change sees it grow, and asks why.

## What always holds

- A check is here because of a fault that would cost data, money or customers.
- A check mends nothing by itself. `sealed` and `made` write only when told to, by the word `write`, and the list of known breaches by `freeze`.
- A new check comes with a made-up fault for each sort it looks for: one without any is a failure.
- An exception stands in the check, by name and with its reason, never in the file it is made for.
- They read the text and run none of what they read, but for `made`, which loads the server's lists of addresses and of **Tools**.
- `core-names-none` sees a **Kind** in a comment, or in what the made-up people write, only when somebody has a folder of **Packages** and names it.

## Doors

`check [read|fast|full|release] [<name>]` runs them all, or the one named; one alone is never a pass. A new check is one more line in [check](check), with the seconds it may take. At that limit it is stopped, and that is a failure.

Every check is a program of its own and is called the same way: without arguments it reads the tree it stands in and writes nothing. It prints a line for each fault,
`<file>:<line> <what is wrong and what to do>`, and when all holds it says how many files it read.

| Exit | Means |
|---|---|
| 0 | all holds |
| 1 | something does not hold |
| 2 | it could not start |
| 3 | nothing is wrong, but not everything could be tried here; `check` says what. `check release` takes it for a failure |

Outside `brain/` it is started from one place, the gate `brain-sealed` of [`shared/checks`](../../../shared/checks/README.md).
