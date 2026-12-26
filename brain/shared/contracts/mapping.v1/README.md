# mapping.v1 · how an outside answer becomes facts

A Mapping is a node of data that a `request` step, or a `map` step over a hook fact (12 Dec 2026), names (automation.v1). The worker
applies it to its input, a request's `ok` answer or the hook fact's value, the same way whatever the input (13 Dec 2026: one write path
for both): copied paths, literal values and a fixed list of converters. It does not compute or guess. By default it writes
facts; with write "fields" it edits the node's own body.

## What is in it

| File | What it holds |
|---|---|
| `mapping.schema.json` | the Mapping node body (`#`), the `mapped` fact one item writes, and the `cursor` fact |
| `golden/accept-*.json`, `golden/refuse-*.json` | must-validate and must-refuse examples, checked by `shared/checks/gates/contractgoldens` |

## The shape

```
Mapping { kind:"Mapping", name?,
          each?:  "items[*]"                         where the items are; the only place [*] may appear; absent = the root is one item
          key:    "id"                               the item's outside id; an item without it is skipped
          cursor?:"nextSyncToken"                    a path in the answer's root, kept and sent back as {"copy":"cursor"}
          node:   {in:<collection>, kind, match:"external_id"}
          fields: {start:"start.dateTime", ...}      up to 32; fact field <- path inside the item, or a literal {value:<scalar>}
          as?:    {start:"time", ...}                converters: string int time bool
          max_items?: 1..1000 (500),
          next?:  {more:"has_more", offset:"offset", limit?: 1..50 (50), resume?: true} }   the next piece of a long answer; needs each, not with cursor
                  | {last:"timestamp", arg:"after", more?:"next", ...} (keyset, 14 Dec 2026)
                  | {cursor:<op tree>, arg:"after", as?:"int", keep?:<op tree>, ...} (any other, 15 Dec 2026)
  added 12 Dec 2026, back-compatible; 13 Dec 2026: any Mapping, whichever step applies it (automation.v1 rule 27):
          node.key?: {space:<group>, prefix:"<p>"}   the node at core_space_key_id(space, "<p>:<item key>"), as a keyed create (rule 19)
          node.in:   or an account target {account, of, grant}, exactly as create's `in` (rule 23)
          write?:    "facts" (default, today's mapped fact) | "fields"
          rules?:    {<field>: {newer:"<guard field>", at:"<path in the item>"} | {once:true}}    only with write "fields"
```

## What it writes

- **Fields are written as facts, never as node edits.** Each item finds or creates its node at
  `core_key_id(<connection>:<match>:<key>)` as the automation's identity, body `{kind, <match>: key}`, linked `in` the collection,
  and writes one fact `{kind:"mapped", mapping, request_id, fields:{...}, skipped?}` on it, source `broker:<connection>`. The newest
  fact is the current value; the facts in order are the history. (This settles the walk-through's open point.)
- **A missing path writes no field.** A value that is present but does not convert is left out and named in `skipped`.
- **A literal** `{value: <scalar>}` (13 Dec 2026) is written as it is, in every item: a string of at most 120 characters, a number, a
  bool, or null (null writes nothing, in either write). No object, list, template or formula; not `kind` (reserved). A
  converter `as` names for it applies to it as to a copied value. Goldens accept-11, accept-12, refuse-14, refuse-15.
- Converters: `string` any scalar as text; `int` a whole JSON number or a string of decimal digits; `time` an RFC 3339 string, kept in
  UTC; `bool` `true`/`false` only. A field with no converter keeps its JSON scalar; an object or array is skipped.
- The cursor is a `cursor` fact on the automation (source `worker`); the newest one is sent back.
- The `answer` fact (automation.v1) says how many facts were written. Items past `max_items` are not written.
- The same `request_id` maps once: a repeat writes nothing (the stand's test 1).
- **`next`** (added 28 Nov 2026, back-compatible): while the answer's root carries JSON `true` at `more`, the worker requests again,
  with the argument `offset` set to the number of items the earlier pieces carried (the worker counts them; nothing is read from the
  answer for it), at most `limit` times in one request step. Each piece is its own request (id from the item, the step and the offset),
  answered, mapped once and given its own `answer` fact. After each piece the offset reached is kept as a `cursor` fact naming the
  work item, empty after the last piece: a re-claimed item goes on from it, another item starts at 0. More pieces than `limit`: the step fails and the offset reached stays on record. An item claimed
  again after a lost lease goes on from its offset; a new item starts at 0 and, since every row is written once per request, writes nothing
  twice. A Mapping does not switch between `cursor` and `next`: each reads only its own cursor facts. With `next`, a piece whose items
  do not all carry `key` (within `max_items`) fails, its answer fact says how many did, and nothing of it is written: a long load
  never reports ok on rows it could not place (29 Nov 2026).
- **`next.resume: true`** (added 13 Dec 2026, back-compatible, opt-in, on either form of `next`): on a scheduled `for_each` automation
  (trigger `every` with `for_each`) each slot is a new work item, so a cursor kept per item is not read again: every slot started at
  the first piece, and a list longer than `limit` pieces failed each slot. With `resume`, the step keeps one cursor fact per
  (automation, for_each node, mapping), after its last piece, on the automation as any cursor: its kind is `cursor:<node>:<mapping>`
  and it names that `node` beside the item. The next slot for that node reads the newest fact of that one kind and goes on from it,
  however many for_each nodes the automation has. `limit` reached with more left is an ok step (more next slot), not a failure; the end of the list keeps an empty cursor,
  so the slot after starts at the first piece again. The steps after it run as on any slot. Any other run (a hook, a create, a
  schedule without `for_each`) reads its pieces exactly as without `resume`. Use: any automation that walks a long outside list (an
  archive, a history) a few pieces per slot over days.

- **`next.last`** (added 14 Dec 2026, back-compatible): keyset, `next: {last:"timestamp", arg:"after", more?:"next", limit?, resume?}`.
  Each piece after the first sends the previous piece's last item's value at `last` (a path inside the item: a non-empty text, or a
  whole number sent as text) in the argument `arg`; the call fixes an ascending order on that field. Another piece follows while the
  piece carried items, the last item has such a value and, when `more` is named, the answer's root has there neither null, false
  nor "" (an outside `next` link or a `has_more`). The kept cursor is that value, empty at the end; pieces, request ids, `limit` and
  `resume` work as in the other two forms. Items sharing the boundary value may come twice (keyed, so written once). A piece whose last value is the one it was sent
  with (a full piece of one value) is refused, not sent again: it could not advance. With `resume`, the end of the list keeps the newest
  value read, not an empty cursor: the next slot goes on after it (a running cursor over a list that only grows), not from the first. Goldens accept-13, refuse-16.

- **`next.cursor`** (added 15 Dec 2026, back-compatible): the next piece's argument as an op tree over this piece, for a paging style
  the other forms do not name. Its gets read three roots, alone or with a path: `answer` (this piece), `items` (its `each` list) and
  `cursor` (the text this piece was sent, absent on the first); `field(<value>, "<path>")` reads inside a computed value, such as the
  last item: `field(last(get items), "id")`. A text of 1 to 2048 characters or a whole number is the next piece's `arg` (a text, or a
  whole number with `as: "int"`). **The end is said, never guessed:** null, false or "" ends the list; a tree that does not compute, or
  gives another type, refuses the step, so a misspelled path never reads as a list of one piece (`coalesce(get answer.next, "")` says an
  absent token is the end). A cursor equal to the one sent is refused: it cannot advance. No clock. Pieces, request ids, `limit`, the
  kept cursor and `resume` work as in the token form; with `resume`, `keep` (an op tree over the last piece) is what is kept at the end
  of the list, "" without it. A refused step leaves the cursor kept before as it was. Goldens accept-14, refuse-18..20.

## write "fields" (12 Dec 2026)

- Each item is one edit of its node's body at the revision read, as `set_field` edits; a new node is made with its fields in the
  create itself. A 409 (stale revision) reads the node again and tries once more; a second refuses the step ("conflict").
- `kind` and the `match` field are never set by fields. **A null or missing value writes no field**, and refuses nothing (only under
  write "fields"; facts keep their rules above). A value that does not convert is left out, as above.
- `newer`: the field, and its guard field set to the time at `at` (a path in the item, read by the `time` converter), are written only
  when that time is later than the guard holds (or the guard is empty); equal or older leaves the field out, counted in the answer
  fact's `skipped_older`, never refused. An `at` that is no time leaves the field out. The guard is a field the mapping does not map,
  never `kind` or the match field.
- `once`: the field is written only while the node holds none; a held value leaves it out, never refused.
- An item whose every field is left out writes nothing and is not counted in `written`.
- Every edit carries the run's cause (automation.v1 rule 3): the automation and the hook fact id, so each field set is traced to its
  event. `rules` only with write "fields". Goldens accept-09, refuse-12, refuse-13.
- **Any Mapping, whatever its input** (13 Dec 2026): write "fields", its per-field once and newer, `node.key` and the Person's
  `node.in` work on a request step's answer exactly as on a hook fact, by the same write path and the same checks (as run_as with
  the run's cause; the node visible, changeable and of `node.kind`; one 409 retry; newer and once skip, not refuse; null or
  missing not written). A request with `next` (and `next.resume`) reads write "fields" piece by piece as it reads facts, with the
  same cursor facts. Goldens accept-11, accept-12.

## nodes: extra nodes per item (19 Dec 2026, back-compatible)

- `nodes`: 1 to 2 entries `{key: {prefix}, target, kind, fields, about?}`, each an extra node an item writes beside its own node, in
  the same step: one answer is still one call (no request more, the cursor untouched). The mapping needs `node.key`.
- **Key.** The extra node is at core_space_key_id(node.key.space, `<prefix>:<the item's key>`): the same item key the item's own node
  is keyed by (not that node's id), so a repeat finds the same node. Its prefix is its own: not node.key's, not another extra node's.
- **target** is filed as `node.in` is (a Collection's id, a `@seed:` key, or the target of R23 with its checks in the create's own
  transaction); a copied Person in it only where `node.in` may take one.
- **kind and fields.** `fields` has the grammar of `fields` (paths, literals, op trees over the item; no converter of `as`). They are
  written **only to that node**, the write "fields" way whatever `write` says: a new node is made with them in the create; a node found
  there is edited once at the revision read (a 409 read and tried once more, then refused), as run_as, which must see it, may change it,
  and it is of `kind`. A null or missing value writes no field; an extra node whose every field is left out is not written. Under write
  "facts" the mapped fact has the item's own fields only: an extra node's values are not in it, nor in any reason.
- **about**: automation.v1's keyed target `{key, space, prefix}` (no hop), read as run_as with `answer` the item (e.g.
  `{"copy": "answer.id"}`); the extra node gets one about link to that node. A target run_as does not see, or that does not resolve, is
  skipped and counted, not refused.
- Every write is run_as's (its write checks apply, written_by included) with the run's cause. An extra node the core refuses (400) is
  counted and the piece goes on; any other refusal stops the piece as for the item's own node. The answer fact's reason has counts
  only. Goldens accept-32, refuse-21..23.

## Not in v1 (walk-through, gaps 7–9; each a reviewed build before the use that needs it)

Exact decimals and scale, `lower`/`email_address`/`domain`/`base64url`/first-URL converters, `[field=value]` filters,
links between mapped nodes, a page cursor beside the sync cursor, a status that resets the cursor.

A published `.vN` is frozen. Back-compatible change: `shared/checks/gates/seal seal` in a reviewed pull request. Breaking: `mapping.v2`.
