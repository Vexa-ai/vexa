# language.v2

What a package may say to be run: conditions, automations, mappings and tools, as data with one set of words.

## Why it exists

A package brings no code into Core. It says what should happen, in a closed language that Core can read, bound and refuse. Whoever reads
a package can tell all it will ever do.

## The tree

```
language.v2/
  words.schema.json         the words all of them share: a path, a copy, a value, an operation, a time, a target
  condition.schema.json     when something holds: in an automation, a tool or a search
  automation.schema.json    what fires a run, when it goes on, and its steps
  mapping.schema.json       how an outside answer or event becomes records
  tool.schema.json          a tool a person or an agent may call, and its steps
  examples/                 one value a file, accepted or refused
    condition-cases.json    conditions with what each must answer; both readers run them
```

A word is defined once, in `words.schema.json`, and means the same in all four.

## How it works

When a task is done, note the time on it:

```json
{"kind": "Automation", "name": "task-done-at",
 "run_as": "11111111-1111-4111-8111-111111111111", "scope": "33333333-3333-4333-8333-333333333333",
 "trigger": {"on": "change", "kind": "task", "field": "state"},
 "when": {"all": [{"path": "record.state", "op": "eq", "value": "done"}]},
 "steps": [{"action": "set_field", "on": "record", "field": "done_at", "value": {"now": "time"}}]}
```

The package's own identity, `run_as`, does the work, with only the rights it was given. Every write is checked by Core as any caller's.

### Values

- A value is a literal, `{"copy": "<path>"}`, or an operation of the closed list, `{"op": ..., "args": [...]}`.
- A path starts at what the run can see, such as `record`, `prev` (the record before the change), `fact` (what fired it), `answer` or
  `failure`. It has no index, filter or wildcard.
- `{"now": "time"}` is the clock of the run; `plus_days` or `plus_minutes` move it ahead.
- An operation that cannot be worked out refuses the step. It is never written as nothing.

### Conditions

- Types are strict: true is not 1, "1" is not 1. Numbers order as numbers, texts by their bytes; any other pair is false.
- A field that is not there is false for everything but `missing`. A null that is there exists.
- A time is written with its zone and at most six digits of a second, or as whole Unix seconds.
- A search condition is answered by the database, and reads only the record. The Worker answers the others. Both give the same answer
  to every line of `condition-cases.json`.
- **Only code can tell**, since reading the text loses it: `NaN`, and a number that does not survive being read, such as `1e-400` or
  `9007199254740993`. Such a condition is refused; its lines are marked `"seen_by": "code"`.

### Automations

- **Who may.** Core runs an automation only when the operator wrote its current revision and its identity belongs to a package in force.
  Any other is not run, and says so in a `run` fact.
- **A step that repeats does nothing twice.** A record is made at a key, a link that is there is done, an outside call has its own id.
- **`require`** stops the run without a fault. **A failed step** ends the run, then `on_fail` runs once.
- **`each_linked`** and **`for_each`** reach only what the identity may see, up to the limits of `limits.v1`; what is left over is said.
- **A schedule** makes one run a slot. `every` counts whole periods since 1970; a slot missed while the Worker was away is not made up for.
- **A time of day** (`daily`, with a `zone` by name and, if wanted, `days`) makes one run a local day. A day whose clock skips that time runs
  as far past the gap as the time was into it; a day that has it twice runs at the first. When the Worker was away, the newest missed time
  runs once, late. One that passed before the automation's present revision was written does not run.
- **A list of triggers** fires one automation from each of them, with at most one schedule among them. Every rule about a trigger holds for each,
  and one event gives one run however many of them it matches.
- **`each`** does a step once for each linked record (`each.id`, `each.record.*`) or for each member of a list (`each.item`). One refused is noted on the
  work item and the others go on; the step fails only when all do.
- **`save_as`** keeps what a step left, read by later steps at `steps.<name>`: `id` for a record made, `answer` for something asked for, and
  `all`, the list of those, under `each`.
- **A person's own collection** (`account`) is open only while that person's Grant on the named connection is good. That is
  read again in the transaction that writes. No id from a field is trusted for it.
- **`grant`** gives sight and nothing more, only to the person the event is about.
- **A sealed automation** (`snapshot`, `put_copies`, `verify`) has an identity of its own that nobody can join, and writes back only
  copies such an automation made.
- **`request`** goes through the Broker: the call must be declared on the connection and stand on the outside list.

What the schema cannot check is checked before the release goes in: the numbers of `limits.v1`, that a grant's connection is the
trigger's, and that the guard field of `newer` is not the field it guards.

### Mappings

- An item without its key is skipped, or, in an answer read in pieces, fails its piece. The same item again finds the same record.
- `write: "facts"`, the default, keeps each answer as a fact; `write: "fields"` edits the record, with `newer` and `once` to guard a
  field. A missing value writes nothing.
- A long answer is read in pieces, `next`. The end is said by the answer, never guessed; a piece that would not move ahead is refused.
- A mapping keeps what it names. The rest of an answer is not kept.

### Tools

- A tool runs as its caller, all of its steps or none.
- `$in` is an input, `$open` the open record, `$own` the caller's own record this tool made. A value the caller sends is data, never
  read as a word of the language.
- An edit may work a value out of the record it edits (`$field`), and refuse with `check` and a sentence, `say`.
- `existing: "unend"` brings back the caller's own ended record instead of refusing the call.
- A create may be keyed by its inputs, so the same inputs make one record a caller.

## Today → target

| Today | Here |
|---|---|
| `predicate.v1`, and the condition of `automation.v1` | `condition.schema.json`; `past_within` and `future_within` work everywhere |
| `automation.v1` | `automation.schema.json` |
| `mapping.v1` | `mapping.schema.json` |
| `toolstep.v1`, and the shape of a tool in code | `tool.schema.json` |
| the list of operations, copied into three schemas | `words.schema.json`, once |

A package is written in one version. Packages move by being installed again; `v1` goes when no installed record is written in it.

## Run and check it alone

```
shared/checks/check fast contracts
```

It needs no database and no service: every schema is read, every example is judged, and each must be judged as its name says.
