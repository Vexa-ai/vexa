# ops

The operations a value may use, such as `add`, `concat` or `time_diff`: one closed list, worked out inside this process.

A package cannot bring code, yet it needs a sum or a date. So a value may be a tree, `{"op": "add", "args": [1, 2]}`, whose arguments may
be trees too. A tree is checked when it is written and has a bound on its size and depth. An operation that does not compute gives
nothing, never a guess. None reads a network, a file or a database; `now_plus` alone reads a clock, the run's own.

```
ops/
  README.md       this page
  __init__.py     the folder is a package
  bounds.py       how large and how deep a tree may be, and how long a value
  core.py         one tree: checked when it is declared, and worked out
  functions.py    names, branches, objects, types and lists, and which types each operation takes
  shape.py        the arithmetic, text and time operations, and what a tree must look like
  time.py         dates, local days, and those that count or add up a list by a key
```

To add one: its function in the file of its subject, its name in `words.schema.json` of
[`language.v2`](../../../../shared/contracts/language.v2/README.md), an example there, and a case in `core/tests/api/language/`.
