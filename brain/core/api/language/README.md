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
  bounds.py            The Limits record applied to an automation: what it may ask for, and what it runs under
  check.py             Can this automation run? Every refusal says which part is wrong and why
  clock.py             The run's clock: the moment a step names, periods, and times read from text
  compare.py           How two values compare: numbers exactly, never a number with a text
  computed_fields.py   Values a declared tool computes in its edit step
  convert.py           The named conversions of a mapped value: links, whole numbers, times and lists
  forms.py             The forms a declaration's names, keys, ids and paths take, and the refusal of one that does not fit
  mapping.py           A mapping: how another service's answer becomes records
  ops/                 the operations of a value: their bounds, the functions, and the walk over them
  paths.py             A value read from a record's body by its dotted path; MISSING when it is not there
  reduce.py            The reduce step: its shape, and what it computes over a list
  repeats.py           A step done once for each of many, and the result a step leaves for later ones
  steps.py             The steps an automation may take: the shape of each, and what each may say
  totals.py            A count or a total over records, inside an automation
  triggers.py          What fires an automation: one trigger, or a list of them, and the slots of a schedule
  values.py            A value in a step: a literal, a copy from the trigger, a path, a key
  when.py              Conditions: how one is checked when it is declared, and whether it holds for a record
  zones.py             Time in a named zone: the local day and clock of a moment, and the moment of a local day and clock
  __init__.py          the folder is a package
```

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py language/      # no database
```
