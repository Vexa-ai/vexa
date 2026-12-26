# toolstep.v1 · a declared tool's step: its placeholders, and `existing`

A declared Tool (`{"kind": "Tool", "calls": [...]}`, the tool door in core/api) runs its steps with the caller's own identity and
rights; a write tool runs them as one batch. This contract is the whole step as the author writes it: which placeholders it may
carry and where, what `existing` may say, and a create's key of inputs. One use is a person-only consent record, revocable by its owner: one press creates it,
a later press closes it, a re-press brings it back.

## What is in it

| File | What it says |
|---|---|
| `toolstep.schema.json` | one step: `$defs/step`. Its op is a fixed name; the four placeholders; `existing`; a create's key of inputs |
| `golden/accept-*.json`, `golden/refuse-*.json` | must-validate and must-refuse steps, checked by `shared/checks/gates/contractgoldens` |

core/api/tools/problems.py `tool_step_problems` checks exactly this schema, in code: a Tool whose steps do not all fit is refused when
it is written (400). `shared/checks/gates/contractgoldens` runs both on every golden and on every
step of every Tool JSON file in the tree, and fails on any step they judge apart.

## Placeholders

A placeholder is an object of exactly one field. The call fills it when the tool runs; a value the caller sends is not filled.

| Placeholder | Filled with | Where it may stand |
|---|---|---|
| `{"$in": "<input>"}` | the caller's input of that name (declared in `input_schema`) | anywhere |
| `{"$open": "id" \| "rev"}` | the id or rev of the node open in the session (a tool with `on`) | anywhere |
| `{"$account": "<key>"}` | the caller's own node at `<key>` in its own group's key space (sign-in writes it) | only as the `dst` of an `in` link |
| `{"$own": "<key>"}` | the caller's own node this tool keyed at `<key>` (below) | only as the `id` of an `end`, `unend` or `edit` |

`<key>` is a key name: `[a-z][a-z0-9_-]{0,63}`. When the tool runs, the door also checks what no schema can see: an input it
does not declare, a missing input, an in link's filled dst whose src this call did not make, a node the caller does not have (R2,
step_limits).

## The time the tool runs: `{"now": "time"}`

A value (13 Dec 2026), as automation.v1's: `{"now": "time"}` anywhere a value stands is the server's own clock when the tool runs,
RFC 3339 UTC to the second (`2026-12-13T10:04:05Z`). `{"now": "time", "plus_minutes": N}` is that time N whole minutes ahead,
`{"now": "time", "plus_days": N}` N whole days ahead; N is a whole number >= 1, at most the Limits record's `now_plus_minutes`
(seeded 60) or `now_plus_days` (seeded 366), and a value carries one of them, not both; a malformed one is refused when the
Tool is written. Only that exact shape is a clock value: an object with any other field, or a `now` other than `"time"` (a Type's
field named `now`, an edit's `set: {"now": {"$in": ...}}`), is plain data. It is filled before the caller's inputs, so a `{"now": ...}` a caller sends is data, not the
clock. Above the record's top, or past 366 days, when it runs: 400, nothing written. Older steps are unchanged: before, a step held no `now` object.

## The caller's own node: `{"$own": "<key>"}`

- A tool's keyed create writes only keys that start with `tool:<this Tool's id>:` (R2, step_limits), and with no `space` it
  writes in the caller's own key space: `core_node_key`, id `core_key_id(key)` as the caller (core/sql/records/ids.sql).
- `{"$own": "<key>"}` names that node: key `tool:<this Tool's id>:<key>` in the caller's own key space, id
  `core_key_id('tool:<this Tool's id>:<key>')` as the caller. It is worked out from the caller and the tool alone. Another
  person's node, or a node another Tool keyed, has another id.
- An edit with `$own` is for a tool with no `on` (a tool with `on` edits only the open node).
- The node must be there and visible to the caller. If it is not: 404 `not_found`, "the caller has no node of its own at this
  tool's key", nothing written. `$own` does not create.

## Re-press: `existing: "unend"`

- Only on a keyed `node` step with no `space` (so a key under the tool's own prefix, in the caller's own key space), and only the
  value `"unend"`.
- When the caller's own node at that key is already there, the create neither answers `existing` alone nor rolls the call back: the
  core unends the node if it is ended (`core_unend`, reason `person`), leaves its body as it is, and answers
  `{id, rev, existing: true, unend}` (`unend`: the undo record's id, or null when the node was not ended). Later steps that name the
  step's `as` name that node. The node is counted as found, not made.
- A later `link` step from that found node whose exact `(src, kind, dst)` is already there and live (no `until` or one ahead,
  its `dst` not ended) is found too: it answers `{src, dst, kind, existing: true}` and writes nothing, instead of 409 `exists`
  with the whole call rolled back. The link is still judged first as any new link is (the caller must be allowed to file in that
  `dst`; a refusal refuses the call). Nothing is revived: an `in` link has no end of its own, so a removed one is simply written
  again; a link to an ended `dst` stays 409. Every other duplicate link (from a node made in this call, or outside a tool call)
  stays 409 `exists`.
- A key that names another node by alias is not the caller's tool-keyed node: such a create answers `existing` as before.
- Without the field, as before: a repeated keyed create answers `existing` and the whole call applies nothing.
- The field is the tool door's: a tool's batch goes to the core without it, and the batch door (`POST /v1/batch`) reads no such
  field.

## One record per inputs: a create keyed by the call's inputs

A create step's `key` may be, besides a fixed text, a key of inputs: an object with `args` and/or `field`:

```json
{"op": "node", "as": "c", "key": {"args": ["a", "b"]}, "body": {...}}
{"op": "node", "as": "c", "key": {"field": {"arg": "of", "path": "name"}}, "body": {...}}
{"op": "node", "as": "c", "key": {"args": ["day"], "field": {"arg": "of", "path": "doc.name"}}, "body": {...}}
```

- `args`: a non-empty list of distinct input names. `field`: exactly `{arg, path}`: `arg` an input naming a record (a string
  input, its value a record's id), `path` a field of that record, `name` or dotted `a.b` (each name
  `[A-Za-z_][A-Za-z0-9_]{0,63}`, at most 8 of them). Nothing else is in the object.
- Only on a create (`op: "node"`), with no `id`, no `space` and no `existing`. An object key with neither `args` nor `field` is
  judged as before (any plain value), so every step written before is unchanged; a fixed text key is unchanged.
- When the Tool is written (problems_in_tool), and again when it runs: each name in `args` is an input the tool declares, and
  `field.arg` is a declared input of type string (or no type). The schema sees one step alone, so it checks the shape only.

The key text is worked out by the core when the tool runs, not sent by the caller:

    "tool:<this Tool's id>:" + hex( sha256( canonical JSON of {"args": [v1, v2, ...], "field": v} ) )

with only those of the two the key names; `v1, v2, ...` the named inputs' values in the order `args` names them (an input the
call did not send is `null`; a value that is a record's id, `8-4-4-4-12` hex in any case, goes in lowercase, as the
core writes ids, so either case names one record; any other value goes in as sent); `v` the value at `path` of the record `field.arg` names. Canonical JSON: keys sorted, separators
`,` and `:` with no spaces, ASCII with every other character as a `\uXXXX` escape (`json.dumps(x, sort_keys=True,
separators=(",", ":"), ensure_ascii=True)`, so any text, a lone surrogate too, has one key). It is a key
in the caller's own key space (no space), so the record's id is `core_key_id(that text)` as the caller
(`seedkeys.key_id(caller, text)`): another caller's same inputs make that caller's own record.

- The record `field` reads is read AS THE CALLER (`core_may_see`). One the caller may not see, or none: 404 `not_found`, "the record
  the key reads is not there for the caller", nothing written. A record without that field: 400, nothing written. An `arg` that is
  not an id: 400.
- **A repeat writes nothing.** When the key is already there, the whole tool call answers `[{id, rev, existing: true}]` (that
  record) and applies nothing: no edit of it, no new fact, no link from any later step, nothing an earlier step did. This is the
  core's own answer to a repeated keyed create (server.Existing), so it stands whatever the tool's other steps are.

Checked offline in `shared/checks/check` (keyed create).

## Unend and an operator's end

An unend, by `$own` or by `existing: "unend"`, undoes any end on a node the caller may change, whoever wrote it. So an
operator's end on the owner's own node stays only if the operator also removes the owner's change right on it.

Checked offline in `shared/checks/check` (own fill) and on a fresh database (91_tool_own, 92_tool_repress_link).

## An edit's computed values: op trees, `$field` and `check` (19 Dec 2026, back-compatible)

An `edit` step may compute what it writes and what it checks from the record it edits (core/api/language/computed_fields.py):

```json
{"op": "edit", "id": {"$in": "section"}, "rev": {"$in": "rev"},
 "patch": [{"check": {"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [{"$field": "text"}, {"$in": "old_text"}]}]}, 2]},
            "say": "old_text must occur exactly once in the section"}],
 "set": {"text": {"op": "replace", "args": [{"$field": "text"}, {"$in": "old_text"}, {"$in": "new_text"}]}}}
```

- **Where.** A value of the edit's `set`, and a patch entry's `set` or `is`, may be a computed value; a patch entry
  `{"check": <computed>, "say": "<1 to 200 characters>"}` (say optional) is a guard. Nowhere else: an op-shaped value in any
  other place (a create's body, a fact, a nested object of a set value) is plain data, as before.
- **A computed value** is an op tree `{"op", "args"}` of automation.v1's op set (core/api/language/ops: the same ops, the
  same arities, the same guard of 64 nodes and 8 ops deep, the same cost limit as it runs; no new op), less `get`, or a field leaf
  `{"$field": "<name>"}`. Its args are op trees, field leaves, and any value a step may carry: `$in`, `$open`, `{"now": "time"}`,
  literals. A value the caller sends is data in the tree, not ops.
- **`$field`** reads one top-level field of the EDIT TARGET's own body: the record this step edits, at the revision the edit
  names, read in the edit's own transaction before any entry of it applies (core/api/records/operations.py read_at; the database's revision
  check refuses the UPDATE if the record moves after that read). A field the body lacks reads null. `<name>` is
  `[A-Za-z_][A-Za-z0-9_]{0,63}`: no dotted path, no link, no other record. The edit's own check (the caller may change the record)
  stands as before. `$field` anywhere else is refused when the Tool is written.
- **As it runs.** The checks run first, in order: one that does not compute exactly `true` refuses the edit, 409 `guard_failed`,
  with its `say`, or the fixed text "the guard at patch <i> check is not met: nothing written"; no field value is in the refusal.
  Then each computed `set` and `is`; one that does not compute (a wrong type, an absent value, past the cost limit) refuses, 409
  `value_absent`, naming its place. A computed `is` is then compared as any `is`. Only a declared tool's call computes: a batch
  sent to `POST /v1/batch` writes an op-shaped value as data, and a `check` entry there is refused 400.
- The schema checks the places, the ops, their arities and the depth; the code also checks the node count and the literal args
  (field, pluck, let, var, the time units), which this shape cannot.

Checked offline in `shared/checks/check` (tool field).


Since 19 Dec 2026: in a declared tool's `edit` step, an op-shaped value in `set`, a patch `set`/`is`, or a `check` computes (automations_ops, plus `$field` of the edit's own target); before, it was stored as data. Op-shaped values anywhere else, and every value a caller sends, stay data.
