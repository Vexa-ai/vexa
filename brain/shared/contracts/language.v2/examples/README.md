# Examples of language.v2

What the language takes and what it refuses, one value a file. `shared/checks/gates/contractgoldens` holds the schemas and the API's
own check to every one of them, so the two cannot drift apart.

- `accept-<n>-<what it shows>.json` is taken, `refuse-<n>-<why not>.json` is refused. The number is only a name; some are left out.
- Each file holds `title`, `schema` (the file it is judged by), `verdict` and `value`.
- `condition-cases.json` lists conditions with what each must answer; the database and the API both run them.

A new word of the language comes with one example that is taken and one that is refused.
