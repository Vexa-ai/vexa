# database

What the API may ask of the database, and what it is answered. Version 2.

- **Concern:** what the API may ask of the database.
- **Without it:** the API could call whatever it finds there, and a function that was changed would fail only when somebody came that way.
- **With the others:** `core/sql` answers. `core/api` asks, by `as_caller` of [request](../../../core/api/request/README.md) and by no other road. `shared/deploy/run` asks for the report.
- **Tried alone:** the same example is run on both sides. The database needs a real and empty PostgreSQL for it. In the tests of the API, `StandInDatabase` of [`shared/stand`](../../stand/README.md) gives the answers, and stops the test
  at any question that no example asks.

## Eve asks for Anna's plan

Eve calls the API with the number of a note that is not Eve's. The API does not decide anything: it says to the database who is asking, and calls a function.

```
1  as Eve, through the browser              core_act_as, before every call
2  core_access(ids => {Plan})               api_may.json: this function is there, and the API may call it
3  no row: Eve does not see it              golden/access.json: "rows": []
```

On a real and empty database this example shows that Eve gets nothing.

## The files

- [api_may.json](api_may.json): **every function the API may call, and nothing else it may do**: what each takes and gives, with which codes it may refuse and what each code means; and which columns of a table the API may read and write by itself.
- `golden/<folder>.json`: **a call and its answer**, for each of those functions, in the files of the folders of `core/sql` they stand in.
- [golden/report.json](golden/report.json): **what the database says of itself** to whoever puts a **Brain** up: the two functions that the user `core_reader` may call, and the API may not.
- [database.schema.json](database.schema.json): **the form of such an example**.

## What always holds

- What is not in the list the API may not call. [`core/sql/create/api-may-call.sql`](../../../core/sql/create/README.md) gives exactly these, and `shared/checks/made` compares the two. Some of them the API never calls by
  itself: the walls of the tables call them in its name, and so it must be allowed to.
- A code that is not in the list is a fault, never a refusal. What people hear for each stands in [request](../../../core/api/request/README.md).
- Each function has an example of an answer, and each that may refuse one of a refusal. Three things no example can show: two that write at once (`40001`, `40P01`, `55P03`), which `core/tests/many-at-once` tries;
  thousands of **Nodes** (`54000`); and the day of an erase, which comes after the days of the **Setting** `erase_after_days`: [`core/sql/erase`](../../../core/sql/erase/README.md) tries that itself.
- One argument more, with a usual value, breaks nobody. One less, another name or another meaning is a new version, and the old function stays until the last API that asks by it is gone: that is what
  `oldest_api` of `core_form()` says. Whoever starts a **Brain** asks that one too, and is answered the same.

## Doors

An example is a call and its answer:

```json
{"asks": {"as": "Eve", "through": "browser", "calls": "core_access", "with": {"ids": ["$Plan"]}}, "answers": {"rows": []}}
```

- `as`, `through`, and `fresh`, `only_look`, `at_group`, `site` where they matter, are what `core_act_as` is told before the call. Without `through` nothing is told: so it is tried what happens then.
- `with`: the arguments, each by its name. `first`: what was done before, in the same database, each in a write of its own. What one of these gives can be `named`, and `$` with that name stands for it in all that follows:
  the value, or of a row its `id`; other columns of a row are named one by one, `{"the run": "run", "the lease": "lease"}`. One of them may also be a new row and no call: `writes` says in which table, and `with` its columns.
- `rows`: each row with its columns by name; for a function that gives one value, that value. `refuses`: the code; `constraint` or `detail`, where they say more exactly why.
- `"?"` in an answer stands for any value. `$` and a name is the id of what has this name in [`shared/stand`](../../stand/README.md). `$in a minute` and `$in a year` are times.

| Name | What it is |
|---|---|
| Dana, Anna, Carl, Boris, Fay, Eve, Acme, Acme Sales, Anna's program | those of `people.py`. Eve is in no **Group** but «all» and the one they have for themselves |
| Plan | a **Node** in the **Group** Anna has for themselves, so only Anna sees it |
| Handbook | a **Node** of Anna's that stands in Acme |
