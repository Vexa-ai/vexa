# pkg · the package compiler and installer

Reads a package's `package.py` as a syntax tree, never running it, and turns what it declares into the records the core stores
(Type, Kind, Tool, Setup, Collection, Connection, Mapping, Automation, Identity, Installed). They go to the brain in one request, `POST /v1/apply`:
the brain compares them with what it has, and writes all of it or none.

For everyone the request is an operator's: `--token-file` names a file with a signed token that names the operator. At a group (`--at <its id>`) it is
that of the person who made the group: their own sign-in (`signin`) will do. Anybody else's is refused by the brain.

| Where | What |
|---|---|
| `corepath.py` | where the brain's folders are, from this file's own place: the core, its contracts, the packages and the broker's list. Every folder may use it |

An install goes to the brain whole, in one request; a release too large for one goes in parts, in order, and a part never names a later one.
| `sdk.py` | the words a package imports (`from pkg import Node, Field, Tool, …`) |
| `read/` | a folder's text to what it declares: the files, the Package line, modules, StepTemplates, a Seeded's fields. Runs nothing |
| `words/` | one file for each kind of word: what it may say, and the record it makes |
| `release/` | a package to its release: every record it writes, who gets which right, and its digest |
| `send/` | the sign-in, one request to the brain and its answer in words |
| `moves/` | a signal: what a package's Types say twice, or hold as text where a link belongs; and the mover from a field to a link |
| `install/` | from the names a person typed to the changes the brain is asked for |
| `__main__.py` | `python3 -m pkg`: build, try, install, back, end and signin |
| `install/released_copy.py` | for `install/boundary.py`, where there is no git: `release.json` names every file of a released copy. `python3 -m pkg.install.released_copy <build>` writes it in an exported copy |
| `release/outside_list.py` | `python3 -m pkg.release.outside_list`: the hashes in the broker's `connection_pins.v1.json`, compared with the packages; `--write` refreshes them, and never adds a call or a caller |
| `unowned.json` | the names that packages refer to and no package declares, by package, each with why: the installer refuses any other, and the list only gets shorter |

Of these folders each uses only the ones above it, and from outside a folder only what its `__init__.py` names is used. The files beside
them are for all. Tests look inside. `tests/doors_test.py` holds this.

## An Entry's home: `view = {..., "home": [<block>, ...]}`

An Entry may draw its page as a home: 1 to 12 blocks, in order. `words/screen.py` checks each; the compiler copies the list
unchanged into the Type's `list_view.home` and the release's sidebar entry, where the Shell reads it (`sidebar.js` readInstalled).

| type | required | optional |
|---|---|---|
| `head` | `title` | `counts` (1-6 of `{label, kind, where?}`, each counted by `GET /v1/tally` with that kind and where), `ref` |
| `ask` | `kind` | `label`, `placeholder` |
| `cards` | `kind` | `where`, `title`, `lim` |
| `recent` | `kind`, `lim` | `title` |
| `rows` | `kind` | `where`, `title`, `lim` |

- `kind`: one of the package's own classes, or a Type it imports under its own name. Nothing else is read.
- `where`: the core's own condition (`check_where`, through `corepath`), on `record.*` paths only, at most the core's `MAX_CONDITIONS` (`core/api/language/forms.py`) in one list.
- `lim`: 1 to 50. Texts: `title` 80, `ref` 200, `label` 40, `placeholder` 80 characters.
- No other key, on a block or in it; anything else is refused by name: `Entry X: view.home ...`.

Example (Wiki):

```python
"home": [
    {"type": "head", "title": "Wiki", "ref": "What your agent knows",
     "counts": [{"label": "Articles", "kind": "Article"}, {"label": "Categories", "kind": "Category"}]},
    {"type": "ask", "kind": "Article", "placeholder": "Search the wiki"},
    {"type": "cards", "kind": "Article", "title": "Start here", "lim": 6,
     "where": {"all": [{"path": "record.lead", "op": "exists"}]}},
    {"type": "recent", "kind": "Article", "lim": 10, "title": "Recently edited"},
]
```

Example (Spaces):

```python
"home": [
    {"type": "head", "title": "Spaces", "ref": "Everything is private until it is in a shared space.",
     "counts": [{"label": "Spaces", "kind": "Space"}, {"label": "People", "kind": "Person"}]},
    {"type": "ask", "kind": "Space", "label": "Find a space"},
    {"type": "rows", "kind": "Space", "title": "Your spaces", "lim": 20},
    {"type": "recent", "kind": "Meeting", "lim": 5, "title": "Latest calls"},
    {"type": "cards", "kind": "ActionPoint", "title": "Open actions", "lim": 8,
     "where": {"any": [{"path": "record.state", "op": "eq", "value": "open"}, {"path": "record.state", "op": "missing"}]}},
]
```

## A View's read: `$older` and `$any`

Two read-time compares a View's read may hold, answered by whoever reads the projection (the Shell's host.js; `../doubles/page_reader.py` is
the reference, and every case of `tests/view_older_any_test.py` is one the Shell's reader answers the same). Both answer a JSON
`true` or `false`, never nothing. They may stand as a field of the read, as a pick of an `each(...)`, and (`$older`, `$eq`) as
the test of an `$any`.

**Paths.** A string beginning `/p/0/` points into the record as read (`/p/0/body/<field>` its field); `@/<...>` into the current
item (`@` the item itself): a linked record `{kind: <link code>, dir, id, body, at}`, a fact `{id, at, by, body}`, a picked row
of an `each(...)`, or an element of a list field. A segment missing anywhere makes the value missing.

**Time.** A string, ISO-8601 with its zone: `YYYY-MM-DDTHH:MM[:SS[.fraction]]` then `Z` or `±HH:MM` (UTC is `Z`). Anything else
(a number, a date alone, a time with no zone, an impossible date) is a missing time. `now` is the time of the evaluation, the
moment the reader answers (the Shell: when it draws or redraws the read).

### `$older`, from `older(<time>, <span>, default=False)`

```json
{"$older": <time>, "than": <span>, "default": <bool>}
```

* `<time>`: a path (`it.<field>`, `at.<field>`), or the newest fact of some kinds, from `facts(it, "<kind>", ...).<field>`:
  `{"$first": {"$facts": "/p", "kinds": ["<kind>", ...]}, "of": "/<field>", "newest": "/at"}`: of the record's facts of those
  kinds, the one whose `at` is latest (facts whose `at` is no time are passed over), and its field at `of`; none → missing.
* `<span>`: a number of seconds, 0 or more (checked when compiled), or a path to one; at read time a path's value must be a
  JSON number (not a boolean, not a string), finite and 0 or more.
* `default`: a boolean, always written (`false` when the View leaves it out).

Answer: `default` when the time is missing or the span is not such a number; else `now - time > span` (strictly: a time exactly
span seconds ago is not older; a time in the future never is).

### `$any`, from `any(<list>, <test>, default=False)`

```json
{"$any": {"$each": <what it goes over>[, "where": ...][, "pick": {...}]}, "test": <test>, "default": <bool>}
```

* The list is an `$each` as everywhere in the read: with `pick` (from `each(...)`) its picked rows; without (from `links(...)`,
  `facts(...)` or `it.<list>`) the items as they are.
* `<test>`: `{"$older": ...}` or `{"$eq": [a, b]}` (from `<a> == <b>`), read with `@` the item. `$eq` is true when both sides are
  present and equal as JSON values; a side is a path (a string beginning `/p` or `@`) or a literal.
* `default`: a boolean, always written.

Answer: `default` when the list is missing, not a list, or empty; else `true` when the test answers `true` for at least one item
(an item's `$older` answering its own default counts as its answer), `false` otherwise.

**Refused when compiled**, each by name: `older` with other than two arguments, a time that is no path or `facts(...).<field>`,
`facts(...)` with no field, a span that is no number 0 or more nor a path, a `default` that is no boolean, any keyword but
`default`; `any` with other than two arguments, a list that is no `each`/`links`/`facts`/path, a test that is no `older(...)`
or `==` (an `any` inside an `any`), and `any(...)` picked inside an `each(...)` (`at` would name two items).

## A View's each: `order`, `desc`, `lim`, `$ne`, `$all`, a second hop

`each(<list>, where=..., order_by=at.<field>, desc=True, lim=<n>, <field>=...)`; `where`, `order_by`, `desc` and `lim` are each's
own keywords, never a picked field. Answered by the Shell's host.js (Shell 1.99.94) and `../doubles/page_reader.py` alike; cases:
`tests/view_sort_ne_hop_test.py` and the Shell's `tests/view_sort_ne_hop_test.js`.

```json
{"$each": <list>, "where": <test>, "order": "@/<field>", "desc": <bool>, "lim": <n>, "pick": {...}}
```

* `where` first, then the kept items sorted by `order` (a path into each item): numbers, then times (ISO-8601 with a zone, by the
  moment), then text; a value of none of these (missing, a boolean, a list) sorts last either way; equal ones keep their order.
  `desc` reverses that (largest or newest first). Then the first `lim` (1 to 200) are kept. The newest note:
  `order_by=at.at, desc=True, lim=1`, read at `/0`.
* `<a> != <b>` → `{"$ne": [a, b]}`: not `$eq` (a missing side is never equal, so it is unequal). Comparisons joined with `and`
  → `{"$all": [...]}`: true when every one is (an empty list is false). `it.id` in a where is the record's own id (`/p/0/id`).
* A second hop: inside an `each(links(it, ...), ...)`, a pick `each(links(at, <LinkKind>, dir=, kind=<Type>), ...)` →
  `{"$each": {"$ends": "@", ...}, ...}`, the records linked to each item (Also at: `where=at.id != it.id` leaves the record
  itself out). The read names that kind in `hops`; the Shell reads the items with their ends of it in one GET /v1/nodes (the
  hop's own items only, at most 20, 50 links each). Two hops at most.

**Refused when compiled**, each by name: `order_by` that is no `at.<field>`; `desc` with no `order_by` or not a boolean; `lim`
that is no whole number 1 to 200; a where that is not `==`/`!=` comparisons joined with `and` (no `<`, `or`, `not`);
`each(links(at, ...))` anywhere but picked inside an each over `links(it, ...)`, or with no `kind`; a hop inside a second hop.
A reader handed an `order`, `desc` or `lim` of another shape keeps no row.

`pkg` at the repo root is a link here. Tests: `tests/`.

# Where things lie

`corepath.py`: where the core's files, its contracts, Vexa's content and the packages lie, from this file's own place. The outside list is pkg/release/outside_list.py, the released copy pkg/install/released_copy.py.
