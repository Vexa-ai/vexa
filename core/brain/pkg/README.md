# pkg · the package compiler and installer

Reads a package's `package.py` as a syntax tree, never running it, and turns what it declares into the records the core stores
(Type, Kind, Tool, Setup, Collection, Connection, Mapping, Automation, Identity, Installed). The install sends them through the core as one batch: all of it or none.

| File | What |
|---|---|
| `sdk.py` | the words a package imports (`from pkg import Node, Field, Tool, …`) |
| `load.py` | reads `package.py`: one reader per word (READERS), and refuses what a package may not hold |
| `compiler.py` | a package → its parts: Types, tools and the release's own Setup (`setup:<folder>/<version>`, numeric version), collections, Base's facts, the Shell's components |
| `templates.py` | a StepTemplate: a named list of steps with parameters, declared by one package and imported like a Type; each `do.use(T, p=v)` in a Tool's, an Automation's or a template's steps is replaced at load by T's steps, filled in, so nothing new is compiled. Refuses an unknown or missing parameter and a template that uses itself |
| `seededread.py` | `X.field`: a Seeded record's body field read at load where a step needs the same text (a practiced job's title: `do.use(MakeAgentJob, title=RecapPractice.job, ...)`, a find on `record.job`), so it is written once in the Seeded's body. The class is the package's own or one it imports; refuses a name that is no Seeded, a field its body does not hold and one that is not a literal text |
| `tools.py` | a Tool class → the Tool record the core's MCP endpoint offers; a tool the core cannot run as declared yet is held: carried in the release, written nowhere (G20) |
| `flows.py` | a Flow → the stage, due and fields of the Types on it, the moves of their Kind/2 (none that needs an act), and a tool per move |
| `connections.py` | a Connection → broker.v1's Connection body, checked against the sealed schema |
| `pins.py` | `python3 -m pkg.pins`: the hashes in the broker's `connection_pins.v1.json`, compared with the packages; `--write` refreshes them, and never adds a call or a caller |
| `automations.py` | an Automation or Mapping → automation.v1 / mapping.v1, checked by the core's own checker, and the patterns that keep a run whole |
| `view.py` | a View class → the Type's page and its read |
| `viewread.py` | the reference reader of a read's shape: what each field answers for one record at one time (pins the contract below in `tests/view_older_any_test.py`) |
| `components.py` | a Component class (the Shell's) → what a page may name |
| `load.py` `Entry` | a sidebar entry the package lists: `label`, one of `kind` (its own Type) or `reads` (waiting, shared, settings), and `fixed`, `last`, `hide_empty`, `icon`; the compiler writes them into the release and the Installed record, and a Type with a page but no Entry gets a made-up plural |
| `load.py` `Words` | the words a package puts on screen (labels of one or two words, the missing mark, times, arrows, date formats), one per package; compiled to `contracts/words.json`; a longer label, a duplicate, an empty text or a mark of the wrong shape is refused |
| `compiler.py` icons | the Shell's `ui/icons/*.svg`, each a 20 px stroke-only path set, compiled to `contracts/icons.json`; an Entry or a Type's Meta `icon` must name one of them |
| `contributions.py` | the extension points `Columns` and `PagePart`: Custom extends App (joined columns on another package's list, titled sections on its record page) and App never names Custom; each compiles to one record of the Shell's `Contribution` Type (a slot field: `columns`, `section`; planned `fields`), filed in the contributor's Setup and ended when its release drops it or `pkg uninstall` ends that release. The merged list holds at most 6 joined columns, each key once; a section title is on a page once |
| `fits.py` | does a record fit its Type |
| `census.py` | the records no installed Type owns, per kind |
| `install.py` | the parts → the core's write operations, with substrate marked, ending with the Setup's landing; refuses names another installed package declares and automations that could never fire |
| `wire.py` | the brain over its /mcp endpoint: sign-in (one renewal at a time), live reads for the plan, one batch write (`write_bounded`: a "bound" 503 retried later, then smaller) |
| `hot.py` | `python3 -m pkg install`: THE install path, hot from the tree (lock, boundary, order, version, patch, real-data stop, tests beside, log, drift) |
| `licence.py` | vexa-licence.v1: `vexa-licence.v1.<payload>.<signature>`, an Ed25519-signed entitlement (org, instances, not_after, products, optional install) as canonical JSON, checked offline against `TRUSTED_KEYS` (empty until the issuing tool's first key); `verify()` returns it or refuses with one reason (form, key, signature, expired, install, product, instances). Not wired into install yet; no package checks a licence |
| `__main__.py` | `python3 -m pkg`: build, sign in, and the one install loop (plan, write, plan again) |
| `source.py` | the boundary a hot install keeps: HEAD holds origin/main, only the packages folder (pkg.corepath.packages_root()) differs from it |
| `release.py` | the boundary without git: `release.json` names every file of a released copy of this tree, and an install runs only from exactly those files. `python3 -m pkg.release <build>` writes it in an exported copy |
| `disk.py` | packages from one or more folders (`<layer>_<name>`), their files as the install is sent them, and the layer check |

## An Entry's home: `view = {..., "home": [<block>, ...]}`

An Entry may draw its page as a home: 1 to 12 blocks, in order. `load.read_entry_class` checks each; the compiler copies the list
unchanged into the Type's `list_view.home` and the release's sidebar entry, where the Shell reads it (`sidebar.js` readInstalled).

| type | required | optional |
|---|---|---|
| `head` | `title` | `counts` (1-6 of `{label, kind, where?}`, each counted by `GET /v1/tally` with that kind and where), `ref` |
| `ask` | `kind` | `label`, `placeholder` |
| `cards` | `kind` | `where`, `title`, `lim` |
| `recent` | `kind`, `lim` | `title` |
| `rows` | `kind` | `where`, `title`, `lim` |

- `kind`: one of the package's own classes, or a Type it imports under its own name. Nothing else is read.
- `where`: the core's own condition (`check_where`, through `corepath`), on `record.*` paths only, at most the core's `MAX_CONDITIONS` (`core/api/automations.py`) in one list.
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

## The real-data stop (pkg/hot.py `needs_words`)

Before anything is written, the compiled plan is compared with what the brain has installed. The install stops with "needs the
operator's words" when the plan retires a seed (an `end` op, a retired tool or automation, an ended copy), removes a Kind or Type
(the new release's `types` against the installed release's), removes a field of a Kind or Type, nested shapes included
(`words.where`), or brings in or changes an automation that sweeps existing records (`every(..., for_each=...)`).
`made_substrate` does not cover a removed field: it counts records that no longer fit, so an empty kind would pass. The stop reads
the Types themselves. Proven in `tests/hot_install_test.py` ("a field removed from a Type (here a nested shape's), in a real plan").

## One run, judged (`--judge v1`)

`install --all --dry-run --judge v1` is a dry run and a real one in one process. It plans as a real install does, the lock held,
prints one JSON line (`judge`, `plan_sha256`, `lines`, `summary`) and waits on stdin for one line. `{"write": <plan_sha256>}`, with
`accept_stops` and `words` when the plan stopped, writes exactly the ops of that plan. Another hash, a no, an end of input, a line
cut short or 60 s of silence writes nothing. The hash covers every op, the landings' batch included; only the note of accepted
stops, added to an install fact after the judging, is left out. A record changed on the brain meanwhile makes the core refuse the
batch whole (its `rev`). origin/main is never fetched: main moving decides nothing (pkg/source.py packages_only). There
is no dry batch sent to the core: the real batch is atomic and checked the same. Either half alone is safe: the caller runs it twice when
hot.py has no `JUDGE` line, and an older pkg given `--judge` sees a `--dry-run`. Proven in `tests/hot_install_test.py`.

## The landings, and `--land`

After the batch that writes every record, each package's Setup is landed on "all" in a batch of its own, in the install's order (a
package after the ones it uses). The core's work at a landing is per Setup, its 30 s bound per batch. The first that fails stops the
rest, and the summary says which landed. A package in between has its new records, release and Installed record; its Kinds' rules,
declarations and tools are still the older Setup's until it lands. `install --land <package>@<version>...` finishes it: it plans nothing,
writes no record and lands the Setup of the version the brain's own Installed record names.

## A View's read: `$older` and `$any`

Two read-time compares a View's read may hold, answered by whoever reads the projection (the Shell's host.js; `viewread.py` is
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
own keywords, never a picked field. Answered by the Shell's host.js (Shell 1.99.94) and `viewread.py` alike; cases:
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
