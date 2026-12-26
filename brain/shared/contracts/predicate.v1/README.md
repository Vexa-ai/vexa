# predicate.v1 · find's condition on node fields

The condition read by `GET /v1/find?where=`. One language, two evaluators kept equal by the cases in `golden/cases.json`: core_when in
SQL (core/sql/reading/conditions.sql), which find calls, and the worker's evaluator in Python (core/api/language/when.py), which it calls
per event. core/tests/reading/conditions.py runs every case through both.

## What is in it

| File | What it says |
|---|---|
| `predicate.schema.json` | the shape: `op`, `literal`, `leaf`, and `when1` to `list3`, three levels of `all` or `any`, 1 to 16 items each |
| `golden/cases.json` | 122 cases: 103 of {ctx, when, clock, expect}, which both evaluators answer as `expect`, and 19 of {text, expect}, which find's check accepts or refuses as `expect` |

## The language

- A condition is `{"all": [...]}` or `{"any": [...]}`. An item is a leaf or another condition, three levels deep at most.
- A leaf is `{"path": "record.<name>", "op": ..., "value": ...}`. The path reads the node's JSON body, one to six names deep.
- eq, ne, lt, le, gt, ge, in, contains and starts_with need a value. exists, missing, past and future have none. past_within and
  future_within need whole seconds, 1 to 31622400.
- Types are strict, at any depth: values of two JSON types compare false (true is never 1, false never 0). lt, le, gt and ge order
  numbers as numbers and strings by their bytes (COLLATE "C"); for any other type they answer false.
- A path that is not there answers false, except for missing. A null that is there exists.
- A time is RFC 3339 with a zone and at most 6 fraction digits, or a whole number of Unix seconds written with no exponent and no
  fraction. 1e3 and 1000.0 are no time, so past, future and the two windows answer false for them.

## What find's check refuses (400, reason `invalid`)

At any depth inside a list or an object:
- NaN, Infinity and -Infinity;
- a number a double does not keep unchanged: 1e400 and 1e-400 (out of its range), 1.00000000000000001 and 9007199254740993 (digits
  lost), which SQL and Python would read apart;
- a time with 7 or more fraction digits;
- a path outside `record.`.

## Beside automation.v1

automation.v1 keeps its own op, leaf, path pattern and `when1` to `list3`, and does not refer to this contract. The two share the
operator list: automation.v1 names 13 (core/api/language/forms.py `OPS`), and find adds past_within and future_within (`FIND_OPS`). A change to
the shared 13 is made to both contracts and to `OPS` together.

## Changing it

`shared/checks/gates/seal write`, then `shared/checks/gates/seal seal`, as for every contract here. A new op or path root comes with cases that both
evaluators answer the same way.
