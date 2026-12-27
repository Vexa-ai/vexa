# kind.v1 · what a landed Kind declaration does to every write

A setup carries Kind nodes (`in` the setup). Landing the setup on a scope (the link scope -110-> setup; core/sql/packages/kinds.sql) keeps a copy
of each declaration for that scope, and every write of a node of that kind that sits in the scope ("all": every node) is checked
against the copy. Editing a declaration alters nothing until a newer setup of the same name is landed. A kind the newer setup no
longer carries is closed there: its nodes stay readable and can't be written. Functions: shared/contracts/sql.v1.

## Kind/1
`{"kind": "Kind", "name": K, "shape": "Kind/1", "fields": [F, ...]}`. A node of kind K carries only the named fields, besides
`kind` and `shape`. Anything else is refused (SQLSTATE 23514, the API's 409). Other members of the declaration are not read.

## Kind/2
`{"kind": "Kind", "name": K, "shape": "Kind/2", "mode": "warn" | "refuse", "fields": {F: {...}}, "moves": {...}, "links": {...},
"other_links": "free", "key": {...}}`. kind.schema.json gives the exact shape. Only `fields` is needed.
- `fields`: each declared field, with `type` (string, number, boolean, object, array, or any: the default), `max` (the most
  characters of a string), `values` (the only values allowed) and `required` (present and not null).
- `moves {field, start, to, any}`: the one field whose every move is checked. A node is made with a value from `start` (any
  value when there is no `start`); a field set for the first time counts as made. A move to S is allowed from a value listed in
  `to[S]`, and from anywhere when S is in `any`. Writing the same value is no move.
- `links {"<code>": {name, to}}`: when the Kind/2 declares `links`, every link of a code from 100 to 999, but 110, that leaves a
  node of K is listed here, and the kind of the node it reaches is one of `to` (any kind when there is no `to`). A Kind/2 that
  declares no `links` checks no link. The codes below 100 are the core's own.
- `other_links`: `free`, its only value, leaves the codes that `links` does not list unchecked; a listed code is checked as above.
  When it is not there, `links` is the whole list.
- `key {field, prefix}`: a node of K is made at the key `prefix` + the field's value (core_node_key, or core_node_space_key in a
  group's key space), so its id is that key's id. A new value of the field needs that key aliased to the node first (a
  `key.alias` record). A node made before the declaration is judged only when the field is written.
- `mode`: `warn` (the default) or `refuse`.

What one write misses is a list of codes: `field:F` (not declared), `type:F`, `max:F`, `value:F`, `required:F`, `move:F`,
`key:F`, and `link:<code>><kind>` for a link.
- **refuse:** the write is refused with the list (SQLSTATE 23514, the API's 409).
- **warn:** the write goes on, and the node gets one record `{"op": "shape.warn", "setup": <setup id>, "kind": K, "what": [codes]}`,
  source `core`, only when the list differs from that node's newest `shape.warn` for that setup. Its shape is record.v1's `shape_warn`.

## Landing
- **One setup a kind on a scope:** a setup that declares a kind another setup name declares on that scope is refused.
- **One name a link code:** across every landed setup, a code has one name; a setup that names it otherwise is refused.
- **Refuse comes last:** a Kind/2 in refuse mode is landed only where every node of that kind in the scope passes its fields
  (`field`, `type`, `max`, `value`, `required`: what any later edit of that node checks again), so no node already there becomes
  one that can't be edited. Moves, links and keys are judged only on a write that carries them. The refusal names how many nodes miss
  and the first five ids.
- **The mode moves only with a newer setup of the same name**, so turning a kind to refuse is a landing like any other.

## Not checked
- A kind no landed setup declares, and a node whose body is not JSON or names no kind.
- Links of the core's codes (below 100), and the landing link 110.
- Links that leave a node whose Kind/2 declares no `links`, and links of a code it does not list when its `other_links` are `free`.
- A link that must exist (at least one of two codes): that needs a check at commit, which kind.v1 does not have.
