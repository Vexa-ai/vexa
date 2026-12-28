# language

The one language that automations, tools and mappings are written in, and the check that a text in it makes sense.

## Why it is here

A package brings no code, only data that says what should happen. That data must be judged before it is in force, and read the same way
when it runs. Both happen here, so they cannot differ.

## How it works

A text in this language says when something happens, on what condition, and which steps follow. For example: when a task's state becomes
`done`, create a note with the task's name. `check_automation` says whether that can run; every refusal names the part that is wrong and
why. When it runs, the same folder says whether the condition holds and what each value is.

It runs nothing itself. Running is [`runs/`](../runs/README.md). The shapes stand in
[`language.v2`](../../../shared/contracts/language.v2/README.md), with cases that every reader of the language is held to.

## The tree

```
language/
  README.md            this page
  automation_limits.py            The Limits record applied to an automation: what it may ask for, and what it runs under
  check.py             Can this automation run? Every refusal says which part is wrong and why
  clock.py             The run's clock: the moment a step names, periods, and times read from text
  compare.py           How two values compare: numbers exactly, never a number with a text
  computed_fields.py   Values a declared tool computes in its edit step
  convert.py           The named conversions of a mapped value: links, whole numbers, times and lists
  forms.py             The forms a declaration's names, keys, ids and paths take, and the refusal of one that does not fit
  mapping.py           A mapping: how another service's answer becomes records
  ops.py, functions.py, shape.py, times.py   the operations of a value, the functions, and the walk over them
  op_size.py           the bounds of an operation tree: its size, its depth and the longest value
  paths.py             A value read from a record's body by its dotted path; MISSING when it is not there
  reduce.py            The reduce step: its shape, and what it computes over a list
  repeats.py           A step done once for each of many, and the result a step leaves for later ones
  pipeline.py             The steps an automation may take: the shape of each, and what each may say
  totals.py            A count or a total over records, inside an automation
  when_written.py          What fires an automation: one trigger, or a list of them, and the slots of a schedule
  values.py            A value in a step: a literal, a copy from the trigger, a path, a key
  when.py              Conditions: how one is checked when it is declared, and whether it holds for a record
  clock.py             Time in a named zone: the local day and clock of a moment, and the moment of a local day and clock
  __init__.py          the folder is a package
```

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py language/      # no database
```

# ops

The operations a value may use, such as `add`, `concat` or `time_diff`: one closed list, worked out inside this process.

A package cannot bring code, yet it needs a sum or a date. So a value may be a tree, `{"op": "add", "args": [1, 2]}`, whose arguments may
be trees too. A tree is checked when it is written and has a bound on its size and depth. An operation that does not compute gives
nothing, never a guess. None reads a network, a file or a database; `now_plus` alone reads a clock, the run's own.

```
ops/
  README.md       this page
  __init__.py     the folder is a package
  automation_limits.py       how large and how deep a tree may be, and how long a value
  functions.py    names, branches, objects, types and lists, and which types each operation takes
  shape.py        the arithmetic, text and time operations, and what a tree must look like
```

To add one: its function in the file of its subject, its name in `words.schema.json` of
[`language.v2`](../../../../shared/contracts/language.v2/README.md), an example there, and a case in `core/tests/api/language/`.

## Also in this folder

- `op_size.py` The bounds of an operation tree: its size, its depth and the longest value.
- `ops.py` One operation tree: checked when it is declared, and computed within its bounds.
- `times.py` The operations on time, and those that count or add up a list.
