# automation.v1 · what an automation is: data only

The brain never stores code that something runs. An automation is a node of data. The worker,
a thread inside brain-api, reads it and runs only the fixed actions below, each as the automation's own identity.

## What is in it

| File | What it holds |
|---|---|
| `automation.schema.json` | the Automation node body (`#`), and the facts the worker writes: `cause` on every record fact a step's write makes, `run` (the last run), `answer` (every request's answer) |
| `golden/accept-*.json`, `golden/refuse-*.json` | examples that must validate and examples that must be refused, each naming the rule it hits (`shared/checks/gates/contractgoldens`) |

## The shape

```
Automation { kind:"Automation", name, run_as:<its own identity>, scope:<collection>,
             trigger: {on:create, kind} | {on:change, kind, field?} | {on:fact, kind, fact_kind} | {on:end, kind}
                      | {on:unlink, kind, link?} | {every: 60..604800 s},
             when?:   {all|any:[leaf | {all|any:[leaf | {all|any:[leaf]}]}]}          at most 3 levels
                      leaf {path, op, value?}  ops eq ne lt le gt ge in contains starts_with exists missing past future
             steps:   1..10 of  write_fact {on, body, source?: {copy: record.<field> | fact.<field>}}
                                set_field  {on, field, value, from?, newer?: {field, value}}
                                create     {in (target | account), key (text | copy | keyed | period), body, also_in?}
                                link {src, dst, kind >= 100} | unlink {src, dst, kind >= 100 | see}
                                end {on, reason} | unend {on, reason}
                                require    {on, field, value: literal} | {on, fact: kind, value: null | "exists"}   a guard, writes nothing
                                grant      {on, to: {account_group: {copy: fact.*}}, kind: see}   under a hook trigger only (rule 24)
                                request    {connection, call, args?, as?, mapping?, on?}
                                map        {mapping, from: {copy: fact.*}}     under a hook trigger only (rule 27)
                                snapshot {list, kind, index_kind, key, in, carry?, report?}
                                put_copies {list, report?}     verify {list, report}
                                reduce     {on, link >= 100, dir: out|in, agg: any|all|count|<op tree>, take?, where: {path, op: eq|ne|lt|gt|in, value} | {age_over: {time, span}},
                                            write, default, detail?+write_detail?, unreadable?: match|skip}   count: unreadable skip, said
                                tally      {on, table, start+end | minutes | microminutes, inputs: {name: value} 1..8, only?, variant?, close?, outcome?}
             on_fail?: 1..3 steps }
  value:   literal | {copy: path} | {copy: path, times: 10..10^9}
  target:  record | {copy: path} | @seed:key | node id | keyed {key: value, space: target, prefix, via?, by?}
  account: {account: key, of: keyed with via and by | {copy: path} under a hook trigger, grant: connection}      only as create's `in`
  period:  {period: true, prefix?: text}      only as create's `key`, only under {every} of whole minutes (rule 28)
```

- **Values are literals or copies, never computed.** `{"copy": "record.x"}` copies a path; any other JSON is a literal. An object whose
  only key is `copy` is always a path. Paths start at `record` (the trigger node's body now), `prev` (its body before the change) or
  `fact` (the trigger fact's body), then dotted names. No index, filter, wildcard or arithmetic. In request `args`, `{"copy": "cursor"}`
  is the cursor this step's mapping kept last time.
- **require** (a guard, read as run_as, writes nothing; run_as may not see the node, or the node has ended (12 Dec 2026): refused, checked when the item runs): `{on, field, value}` is true when that
  body field is the literal (type-strict); `{on, fact, value}` (12 Dec 2026, back-compatible) is true when the node has a fact whose body
  kind is `fact` that run_as may read (value `"exists"`) or has none (value `null`), so an automation does a thing once per record. Not
  true, the run stops there, ok, nothing done. A value-null fact guard is only as strong as run_as's right to read that kind: a fact
  run_as may not read counts as absent (the core does not read above run_as), so guard only on facts run_as writes or may see.
- **write_fact.source** (added 14 Dec 2026, back-compatible: optional; without it the fact's source is `automation:<id>`, as before):
  `{"copy": "record.<field>"}` or `{"copy": "fact.<field>"}`, one top-level field of the trigger record itself, not a literal, a
  template or a deeper path. At run time the copied value must be a string that is one of the fixed prefixes `review:` or `build:`
  followed by 3 to 200 characters of `[A-Za-z0-9._/:#-]`, the whole value; absent, not a string, another prefix, another character
  or too long refuses the step and nothing is written (no fallback to `automation:<id>`). The fact is by run_as either way. The
  prefixes the worker itself trusts (the hook writer's, `automation:`) cannot be copied. A schedule has no trigger record, so it is refused
  (as any copy under a schedule). Goldens accept-102, refuse-106..108.
- **Targets** (`on`, `in`, `src`, `dst`): `"record"`, a node id copied from a field, a `@seed:` key, or a node id.
- **each_linked** (added 25 Nov 2026, back-compatible; on): `write_fact.on` and
  `set_field.on` may instead be `{"each_linked": {to, link, direction, kind, where?}}`: each node linked to `to` (one target, as
  above) by link kind `link` (100 and up) in `direction` (`out`: to → node, `in`: node → to) whose body has kind `kind` and every
  `where` field equal to its literal. The step writes once per node. Only `on` of those two actions takes it (goldens accept-10/11,
  refuse-20..24).
  **items** (added 2 Dec 2026, back-compatible: optional, an automation without it runs as before). `items` (default 1, at most
  the Limits record's fanout_items) lets a fan-out go past the fanout_nodes of one work item: when the step is capped (or links are
  left unread), the rest goes on as a new work item of the same automation, with the same trigger input and chain, that runs only
  that step from the link after the last one taken (`input.next {step, after, n}`, key `<trigger>/next-<step>-<n>`); only the
  `require` steps before it run again (against the records as they are then: a later step of the first item that sets what such
  a require reads gets the next items refused), no other step; on_fail runs for the next item's own failure. Each capped item records the cap. Only a depth-1 item goes
  on (one trigger writes at most items x fanout_nodes nodes; what it sets off keeps fanout_nodes per item); `items` is never on an
  on_fail step, nor on a step that copies `answer` or follows a require that does (the worker's own check: worker_fanout case 15).
  Goldens accept-29, limits/refuse-06.
- **A webhook** is a `fact` trigger on the broker's hook fact (`fact_kind: hook`, broker.v1 `event`).
- **`as`** in a request: `"self"` (sent to the broker as `null`: the connection's own credential, or none for a public one) or a person.

- **snapshot, put_copies, verify** (added 25 Nov 2026, back-compatible). Generic: they copy node bodies
  and put them back; what the copies mean is the data of whoever runs them. A `list` is one
  field of one node, `{of: target, field}`, a list of 1 to 200 objects. snapshot's items are `{name, node, ...}`; put_copies' and
  verify's are `{node: a copy, target}`. An automation with a snapshot or put_copies step has only snapshot, put_copies and
  verify steps: a **sealed** automation (goldens accept-12..14, refuse-25..30). verify alone does not seal. Why each is new:
  `create` writes one node from copied fields, so it cannot read another node's body text, hash it, or write many nodes and an
  index in one write (snapshot); `set_field` sets one field of one node and compares one field, so it cannot replace a whole body
  from a copy, refuse on a sha256 drift, or write several nodes all or none (put_copies); a `when` compares the trigger's own
  values and cannot hash another node's body (verify).

## Rules the worker holds at run time (not expressible in the schema; tested on the stand)

1. **Each step runs as `run_as`, inside brain-api**: the worker
   calls brain-api's own write path with the caller set to `run_as` and the agent claim "worker", so the same database walls
   check it as they check any caller. No token is minted for it and brain-api holds no key that signs brain tokens (its one key
   signs broker.v1 requests only); api.v1's token check is unchanged. The worker sets the cause on the step's transaction. A
   step the identity may not do ends the run `refused`, and nothing of that step is written.
2. **Until the run pass exists:** the automation's current revision is vouched by the operator; the queued revision is the current
   one (an edit after queueing refuses the item); `run_as` is an identity created with this automation, or the operator's identity of
   another automation that lists this one (`{kind: Identity, automation: <first>, shared: [<ids>]}` at `automation-identity:<first>`, written
   by the operator): the automations that make one piece of work together share the Grants and the rights of one identity (30 Nov 2026).
   A sealed automation never shares one.
3. **Chains (2 Dec 2026; replaces the depth cap of 3).** Every write a step makes carries `cause {automation, rev, item, event?, depth,
   chain}` on its record fact and stream event. An item's depth is the triggering write's depth + 1 (a person's write is 0), with no
   top. A person's write, a hook or a schedule slot starts a fresh `chain {id, by, seen}`; an item fired by an automation's write goes
   on in that write's chain. A `set_field` that leaves the node as it was writes nothing (so fires nothing). The same automation
   writing the same value on the same node again in one chain is a loop: refused before the write (reason `loop`). Each starter
   (`by`: the person who wrote, the node a hook landed on, or a schedule's identity) queues at most `chain_work_per_minute` items a
   minute (reason `cap`, never queued). Every stop is a refused `run` fact and a `stop` fact on the chain's node `chain:<id>`,
   filed in `worker:stops`.
   **Limits.** Every count and horizon here (steps, on_fail, every, plus_days, plus_minutes, lead, for_each, fan-out, next.limit, max_items)
   comes from the operator's Limits record (`operator:limits`); an automation's `needs` raises a value only up to the record's
   ceilings. With no valid record the worker starts nothing.
4. **A request names a person only under that person's grant** naming this `run_as` (broker.v1 `grant`); otherwise the step is
   refused before anything is sent.
5. **Every request's answer is written back** as an `answer` fact on the run's work item, the worker's own, ok or not. The
   answer's body is not stored; only what the mapping writes is kept. `on` names a node run_as may change, which a per_person mapping
   names in its fields. Only holders of change on the work item read the answer: the operator and the worker. So a fact trigger
   on `fact_kind` answer fires nothing: run_as reads neither the work item nor its answer.
6. **`on_fail`** runs once, in order, when a step ends `failed` or `refused`. The run stays `failed`/`refused`. It reads why
   (2 Dec 2026): `failure {status, reason, step, core?}`: status `failed` or `refused`; reason the outside service's own reason when a
   request's answer failed, else the worker's; step the index that ended; core the core's answer code when the core refused the
   write. An on_fail entry may be `{when, step}` (the when over `failure.*` and the rest): the step runs only when that is true.
7. **The last run** is a `run` fact on the Automation node (source `worker`): `{state: done|refused|failed, reason, step, at, item,
   rev}`. Whoever can see the automation sees it. `wrote` (12 Dec 2026, additive) is how many ops its steps applied, summed over
   its steps: a repeat at a key, the same link again, a `set_field` that leaves the node as it was apply nothing; a mapping counts
   its answer's `written`. It is 0 on a refused or failed run (goldens accept-87, refuse-88). An automation the worker does not load is never fired and gets one `refused` run
   fact per revision and reason: `contract refused` (its body fails the checker), `not the operator's` (its current revision was
   written by another identity), `limits` (over the Limits record), or `not installed` (its identity is held by no live Setup:
  , 8 Dec 2026; the run_as id, or for a sealed automation, whose identity is self-held, the Automation's own
   id, in the `holds` of a Setup landed on "all" that has not ended). The worker never ends an automation for this: it only refuses.
   A `for_each` schedule slot that finds no matching node queues no item, so it files its own run (12 Dec 2026, additive):
   `{state: done, ok: true, items: 0, wrote: 0, writes: 0, at, started, ended, rev}`, with no `item`. At most one an hour
   (`EMPTY_RUN_SECONDS`, 3600): none is filed while the automation's newest run fact is such an empty run younger than that, so an
   idle automation shows when it last looked without a fact per slot. A slot that queues items files their runs as before.
8. A schedule makes one item per slot (`floor(now / every)`). A slot missed while the worker was off is not run late: the
   first pass after it queues the current slot only (one run when caught up, not one per slot missed).
   `{daily: "HH:MM", zone, days?, retry?, for_each?}` is a schedule at one local time of the day in `zone`, a time-zone name the
   server knows (goldens accept-127..129, refuse-130..133). `days` are the weekdays it runs on, Monday 1 to Sunday 7, each named
   once (every day when absent). Its slot is that local date (`daily/<HHMM>/<YYYYMMDD>`), one a day however long the day is, and
   the newest slot that has come is the current one: an automation written after today's time runs first at the next one, not
   at once. `retry` and `for_each` are as under `every`, and no schedule holds both (refuse-133, refuse-134).
   `for_each.due {field, lead}`: a node is due when its `field` (a time) is at most `lead` seconds away, or past. `lead` is a whole
   number, or (2 Dec 2026) `{on, field, default}`: the seconds in `field` of the node `on` names (the same targets as `require`'s
   `on`: the record, or a node it names), read as `run_as` each slot (a JSON integer or a string of decimal digits), at most the automation's `due_lead_seconds`; `default` when that node is not
   named or readable or the field has no whole number >= 0. The Limits check applies to `default`. Whoever may write that field
   moves the lead anywhere from 0 to that top: name a node only its owner writes.
   `for_each.grant` (12 Dec 2026, additive; not with `space`; goldens accept-92, refuse-93, refuse-94): a connection name. The
   slot lists each node of `kind` among the records of every person whose live Grant on that connection names this `run_as`, found
   as a grant trigger finds them: the Grant at `grant:<connection>:<run_as>` in the person's key space, good now (not ended, not
   revoked or expired, active); their record is their Person node, or a node `in` one of their own collections. Any kind
   works. The candidates are the Grants the operator sees; a slot stops at `for_each_nodes` nodes and the next goes on from there.
   An ended Grant, or one naming another identity, lists none of that person's nodes. Each item names its person, and the run
   checks the node's person and Grant again before any step (`trigger.person` names them). A Grant itself is not listed: `run_as`
   does not see Grant nodes.
   A `for_each` node ended after its slot listed it is absent when its item runs: the run is refused before any step.
9. A step with `record`, `prev` or `fact` on a schedule trigger has nothing to read: the run is refused with that reason.
10. `set_field` with `from` edits only if the field still holds `from`; a stale revision is 409 and nothing is written.
    `create` at the same key again writes nothing (the key is derived from `run_as`). `link` again with the same src, dst and kind
    writes nothing and the step is done (28 Nov 2026; before, the core's 409 ended the run refused).
11. **each_linked is read as `run_as`** (get_node with ends): a link or a node `run_as` may not see is never listed, so a fan-out
    reaches only what the automation's own identity may see, and each write is checked by the core as `run_as`'s. A node the core
    refuses (or whose `set_field` `from` does not hold) is named on the work item and the others still get theirs; the step is
    refused only when every node refused. At most fanout_nodes (Limits record) per work item over all its fan-out steps, in link order, each
    once; past that the work item says `fanout-capped` and the rest is not written (`fanout-unread` when links were left unread). Who wrote a link is not looked at: a link anyone with change on its source wrote
    counts (a bounded task's link is not told apart; that needs a stored mark, a schema step not taken here).

12. **A sealed automation's identity is self-held.** The worker creates it itself (core_node_self: the node's id is its maker's),
    body `{kind: Identity, automation, sealed: true}`, so it alone has change on it; nobody may join it (checked on each run) or grant
    on it, and brain-api refuses a signed token naming it (401). An identity the operator made never runs a sealed automation, and
    a self-held one never runs anything else (its automation stays sealed, or its guard refuses).
13. **snapshot** reads the list's node and each item's node as run_as. For each item it writes a copy `{kind, from: the node, name,
    sha256, body: the node's body text}` at `<key>/<name>`, and one index `{kind: index_kind, from: the list's node, items: [{name,
    node: the copy, sha256, and the item's other scalar fields}], hash: sha256 of the items, and the list node's fields named in
    carry}` at `key`; keys under run_as, each `in` the step's `in`, all in one write with the report `snapshot {index, count}`. An
    existing key is refused, nothing written (`snapshot_refused {reason}`).
14. **A copy counts only when snapshot wrote it**: written by the self-held identity of a current sealed automation (its identity's
    `automation` is one of worker:automations', sealed, run_as it), never edited (rev 1), its sha256 its body's, its body a node
    body with a kind. One sealed automation may put another's copies (snapshot and put_copies are usually two automations).
15. **put_copies** puts every item's copy onto its target in one write with the report, or nothing. A target is written at the
    revision read only if run_as **alone** has change on it (no other live change grant, and in no collection, whose holders would
    change it too), it is not run_as's own identity, and its kind is the copy's. **Drift**: the sha256 of its body is not the one its
    newest `put` fact by run_as names; then nothing is written. No such fact: the first time. The same copy again writes nothing.
    Each edit gets `put {copy, sha256, from_rev, to_rev}` (source automation:<id>); the report is `put_report {count, written}`, or
    alone `put_refused {reason}` (one fixed word).
16. **verify** compares the sha256 of each item's target body (read as run_as) with its copy's; `report` gets `verified {count}` or
    `drift {names (at most 50), count}`. It writes nothing else.
17. **A node handed to a sealed automation is its alone, by grants**: change to its identity, every other change ended, out of every
    collection; from then on the core refuses every other writer, the operator's token included (edit, fact, link and grant all need
    change on it), and the only writer is put_copies from copies snapshot wrote. Readers keep the `see` grants it had. The operator
    acting through snapshot and put_copies (it writes the sealed automations and the lists) is allowed. Open, needs a schema step: a node its holder filed into a collection the
    sealed identity cannot see keeps that holder's change (the walls hide the `in` link). Checked on the image as J1..J14.

18. **`tally`** (added 25 Nov 2026; back-compatible: a new action, every v1 automation keeps its verdict) is the one action that
    does arithmetic, and it carries no logic of a domain: the table is data on the `table` node, whose current revision must be the
    operator's. Its data: `unit` (a plain name, a-z, 1..16), `factors: [{what, per_minute}]` (whole numbers per minute, in the
    unit) and `choose: {inputs: {<input>: {<value>: count | zero | none}}, uses: [{factor, when?: {<input>: [values]}}]}`. The
    action looks up each input `choose` names (unnamed inputs are only for `when`), uses whole minutes (`minutes`, a whole number,
    or `end − start` rounded UP once), adds the per-minute factors that apply and multiplies, exactly (no division, no rounding).
    **Since 28 Nov 2026 (back-compatible):** `end − start` is taken between the two times each cut to its whole ms (as a
    JavaScript Date keeps them), so 60 000.5 ms is 1 minute; and `microminutes` (a whole number of 10^-6 minutes, in place of
    `minutes` or the times) gives a fractional count: total = microminutes × factors / 10^6, rounded half-up once,
    and needs reconciliation unless microminutes × factors is whole in thousandths of the unit; the target gets `microminutes`
    in place of `minutes`. Specimens: accept-25, refuse-62.
    It edits the node `on` (run_as needs change on it) with `state` tallied | nothing | needs reconciliation, `reason`, `minutes`,
    `<unit>_per_minute`, `total_<unit>`, `table` (the table node's id). An input whose value is `none`, or 0 minutes: nothing,
    total 0. An input `zero`: tallied, total 0. An input missing or with a value `choose` does not list, missing or conflicting
    times, or a table without the data or a factor it names: needs reconciliation, total 0. `variant` picks `choose.<variant>`
    (its own `{inputs?, uses}`); `only` lets only these factor names apply. A target is tallied once: the same answer again
    writes nothing; any other is refused (a correction is a new node). A target that does not exist yet refuses the item.
    `close: true` closes an open target: only from state `open`, once, after which it stays closed (the same answer again writes
    nothing, any other is refused); `outcome` is written with it, `result` names the reason or `tallied`; an answer that needs
    reconciliation keeps the open total. Specimens: the goldens accept-15 to accept-20 and refuse-31 to refuse-40.
19. **Keyed targets** (added 25 Nov 2026): `{key, space, prefix}` names the node at core_space_key_id(space, prefix:key)
    (core/sql/records/ids.sql, schema step 26). `via` follows one hop: the node id that node carries in that field, read as
    run_as; no such node or no id there refuses the step. As create's key it writes the node there; the core refuses a run_as that
    is not in the group (a member at any depth, or a grantee of change on it); the group has change on what is written; the same
    key again writes nothing.
    **Whose record a hop follows.** A hop is followed only when that node's current revision was written by run_as or by the
    operator (the worker's check since 25 Nov 2026, written here now). `by` (added 27 Nov 2026, back-compatible; only with `via`)
    names one identity: the hop is then followed only when the node's current revision was written by exactly that identity, and
    neither run_as nor the operator counts. Any other writer refuses the step and nothing is written.
    **The block risk, named.** The first writer at a key wins (the same key again writes nothing). Whoever is in the group, the
    operator included, can write a node at a key first: a hop with `by` never follows it, but nothing else can be written at that
    key, so whatever depends on it stays refused until that node is gone. The worker records each such refusal on the run.
20. **A multiplied copy** `{copy, times}` (added 25 Nov 2026): a JSON integer or a string of decimal digits, >= 0, times a power
    of ten, exactly, at most 2^53 (exact in every client). In a create or write_fact body anything else refuses the step (such a
    value is never left out, and a negative one never passes).
21. **past / future** (added 25 Nov 2026): the path is a time (RFC 3339 with a zone, or whole Unix seconds) at or before / after
    the worker's clock when the item runs; anything else is false. Whole numbers are Unix SECONDS (a stamp in thousandths reads as far
    in the future). It is read only when an event runs the automation: nothing fires later when a time passes with no event (a
    schedule may not read a record), and a retried item reads the clock again.
22. **Only when newer** (added 25 Nov 2026): set_field with `newer {field, value}` writes only if value (a time) is later than
    the time in `field` (or `field` is empty), and writes both; an equal or older one writes nothing and the step is done. The
    guard field is another field than the one set and never `kind` (the worker's check; not expressible in the schema).
23. **A Collection of a Person's own account group** (added 27 Nov 2026, back-compatible): create's `in` may be
    `{account: <key>, of, grant}`. `of` names a Person: a keyed target with `via` and `by` (the Person a record names, the
    record counted from that one writer only), or a copy from the trigger, allowed only when the automation's trigger is
    `{on: fact, fact_kind: hook}`, which the worker counts only from the broker's identity, or `{on: fact, fact_kind: mapped}`
    when every copied `of` is exactly `{copy: fact.fields.person}`: the Person a per_person mapping's result carries, which the
    worker writes, never the answer (added 30 Nov 2026), or a schedule `{every, for_each: {kind: Person, grant: C}}` when every
    copied `of` is exactly `{copy: node}`, the slot's own Person, and that `in`'s `grant` is C (added 12 Dec 2026: the grant
    trigger's own-Person exception, the same one a request's `as` has, no looser; that `grant` equals for_each's is checked by the
    checker alone, not expressible in the schema). When such a step runs, the worker refuses it, writing nothing, unless that Person is
    `trigger.person`, which the run sets only after it found that person again with their Grant on C good, and is the item's own
    node, still a Person run_as sees; it reads that Grant again then, and once more in f below. With a copied `of` under any other
    trigger, or any other copy on a schedule, the automation does not fit automation.v1. The worker works the address out itself and reads no id from any
    field: the account group is the node at that
    Person's own key `account-group:<person>` (sign-in makes it, as the Person); the target is the node at `<key>` in that
    group's key space, `<key>` being the literal in the automation. Before the step writes, all of these hold or the step is
    refused, with one fixed word on the run and nothing written. First, in the same transaction, the worker proves that run_as
    holds `change` on the target; otherwise the check fails. Then:
      a. the group exists and is a Group;
      b. the target exists and is a Collection;
      c. the target's `filed_in` is empty: the core's own list of every `in` link out of it with each link's writer, read
         as its creator (the account's own view of its links does not show a link someone else wrote);
      d. no live `see` or `change` grant on the target is held by "all";
      e. every live `see` or `change` grant on the target was written by a member of that account group or a holder of change on that account group;
      f. that Person's Grant on the connection `grant` names, naming the identity `by` (for a copied Person: run_as), passes
         rule 4's tests now: written by the Person, unexpired, never revoked or expired, `active` from the broker's identity.
    All of a to f are read in the same transaction as the write, and a check that cannot be read counts as failed.
    There is no other way to the target and no fallback. Only create's `in` takes this form.
24. **See for a Person's own account group** (added 28 Nov 2026, back-compatible: a new action): `grant {on, to: {account_group:
    {copy: path}}, kind: see}` gives `see` on one node to the account group at the Person's own key `account-group:<person>`, the
    Person copied from the broker's hook fact or, under a mapped trigger, from the mapped fact (`fact.*` only, never `record.*` or
    `prev.*`). Allowed only when the trigger is `{on: fact, fact_kind: hook}` (counted only from the broker's identity), as for a
    copied `of` in rule 23, or `{on: fact, fact_kind: mapped}` when every grant step copies exactly `fact.fields.person` (added 30
    Nov 2026). Before it writes, all of these hold or the step is refused, nothing written: run_as
    sees the target, holds `change` on it, and wrote its current revision; the target is a record, never a Collection or a Group
    ; the group exists and is a Group (read as the operator). The target checks run again in the
    write's own transaction, its row locked.
    A live `see` or `change` the group already holds on it: the step is done and writes nothing. It is the one grant an automation
    gives; `member`, `change` and `in` stay never an automation's to give, and nothing ends a grant.
25. **A second Collection for a created node** (added 30 Nov 2026, back-compatible: an optional key): create's `also_in` is a target; the new node
    is linked `in` it as well as in `in`, by run_as, who must have change on it as on any Collection a create files into. It lets a node
    that lives in a Person's own Collection (which may be filed nowhere else) also sit in the scope the automations that read it walk.

26. **A `when` the trigger fact decides** (added with W1, back-compatible: no outcome differs): on a fact trigger, a `when` whose
    every path starts at `fact.` and that uses no past or future is read with the event, before any work item exists. False leaves
    no work item, no run fact and no write, as a false `when` read by the run writes nothing today. Any other `when` waits for the
    run, and the run reads every `when` again.

27. **map: a Mapping applied to the broker's hook fact** (added 12 Dec 2026, back-compatible: a new action). `map {mapping,
    from: {copy: fact.<path>}}` applies the Mapping (mapping.v1) to the value at `from` exactly as a request step's mapping is
    applied to its answer: the same converters, `max_items` and `skipped`. Nothing goes outside, so the step is not one of the
    outside steps a 409 never runs twice. Allowed only when the trigger is `{on: fact, fact_kind: hook}`, counted only from the broker's identity, as in
    rules 23 and 24; `from` is a `fact.` copy only (never `record.`, `prev.`, `answer.` or a literal). The connection is the hook
    fact's own source `broker:<connection>`, never the automation's. The request id is a uuid5 of (the automation, the hook fact
    id, the step index): the result is an `answer` fact on the work item (call `map`, status ok, `written`, and for write fields
    `skipped_older`), and the same hook maps once. Refused at run time: a Mapping with `next`, `cursor` or `per_person` (no
    request ran, nothing pages, no person). The Mapping may write the node's own fields at a keyed node, filed in a Person's own
    account Collection (mapping.v1). 13 Dec 2026: any Mapping, whichever step applies it: a request step's answer is written
    by the same path, with the same checks (a copied Person in `node.in` only on the hook fact, as for create). Every write carries the run's cause: the automation and the hook fact id (`event`). Goldens
    accept-91, refuse-91, refuse-92; worker cases in core/tests/api/runs/test_map_step.py.
28. **A key for the slot: `period`** (added 19 Dec 2026, back-compatible: a new key form). Create's `key` may be `{period: true}`
    or `{period: true, prefix: <text>}` (prefix `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}`, no colon). Its value is the start of the slot the
    run belongs to, in UTC to the minute, `YYYY-MM-DDTHH:MMZ` (e.g. `2026-12-21T00:00Z`), after the prefix and a colon when given
    (`merge-duplicates:2026-12-21T00:00Z`). The slot is `floor(t / every)` over Unix seconds (rule 8), so its start is
    `slot * every`: a weekly slot (604800) starts on a Thursday at 00:00Z, the weekday of 1 Jan 1970. The worker reads it from the
    work item, not the clock: the item's trigger `every/<every>/<slot>` and its input's `slot` and `at` must agree, else the step
    is refused and writes nothing. A run claimed late, a second claim of the same item and a `retry` item of the slot all get the
    same key, so the same key again writes nothing and a slot files one record. Missed slots follow rule 8: none is filed late.
    Allowed only in a create step of an automation whose trigger is `{every}` with `every` a whole number of minutes (the form
    is to the minute; with every >= 60 no two slots share a minute); refused under any other trigger and as a value anywhere
    else (a body, an argument, a keyed target's key), by the checker and the schema alike. It alters no grant and no read:
    the create writes as `run_as` as any create does. Goldens accept-123, accept-124, refuse-123..126; worker cases in
    core/tests/api/language/test_period_key.py.

## Choices made in this contract (for the seal)

- The when vocabulary is flows.v1 §2 without `script`, `notify` and `hand_job`; `state.x` from the design is not in v1 (nothing
  defined it).
- `on_fail` steps have no `on_fail` of their own, and no path to the failure: the failure is already the `answer` and `run` facts.
- Kinds `member`, `see`, `change` and `in` (1, 2, 3, 5) are grants and are never an automation's to give or take; `link` takes only
  kinds >= 100. `create` links `in` its own collection, which is part of the action.
- Not in v1, each a reviewed build before the use that needs it (walk-through, gaps 5–11): a `due` trigger, more converters, path filters, paging, per-person templates, meter paths.

A published `.vN` is frozen. Back-compatible change: `shared/checks/gates/seal seal` in a reviewed pull request. Breaking: `automation.v2`.

**The one exception (1.0, 24 Dec 2026): check_states and project are taken out.** Two fixed actions of 25 Nov 2026, a rule
interpreter over the Types' data, are no longer in the core, and the schema no longer accepts them. That is a breaking change made
in v1 and not as a v2, for this reason: no package of the open Brain or of its own packages names either action, so a v2 would move
every reader and every seal of the contract for a shape nobody uses. What it means for an automation that still names one: the worker never
fires it, and files a refused run on it once per revision while the worker runs (again after it starts again), "contract refused: ... no such action" (core/api/runs/loading.py, unfit).
Every other part of v1 is as it was. A later narrowing has no such exception: it is `automation.v2`.

- **reduce** (13 Dec 2026, back-compatible: a new action). The result is over what run_as can see, and nothing else: everything
  is read as run_as (the worker's operator reads nothing for it), so the automation's author picks a run_as that sees what the step must judge.
  The links of kind `link` in direction `dir` that run_as may list on `on` (an ended link, or one to an ended node, is left out);
  their nodes are read only for the top-level fields `where` and `detail` name. Each is checked by `where` on its own body:
  `{path, op, value}` (a dotted path in that body; ops eq ne lt gt in, compared as `when` compares) or `{age_over: {time, span}}`
  (now − body[time] > body[span] seconds; a time or a span that is missing or not one counts as over, both alike). `agg` any |
  all | count goes to `on`'s field `write`, `default` when no node counts; `detail` (a body path) of the first readable matching
  node goes to `write_detail` (null when none). A link run_as lists whose other end it may not read is not read: under `unreadable`
  match (the default) it counts as matching, one bit under any or all (all over such nodes only is false); skip leaves it out. A
  count must say `unreadable: skip` (refused otherwise), so no number counts what run_as may not read. A link the core does not
  list to run_as is not there for the step. One edit at the revision read; nothing written when the fields are the result already,
  so its own edit queuing it again writes nothing. run_as needs change on `on`; more links than fanout_reads reads, or nodes
  left unread: refused, no partial result. It runs from the existing trigger shapes: on change of the subject's kind, an `every`
  for_each schedule for age_over, and `on: {each_linked: {to: record, link, direction, kind}}` (no items) under a change of the
  linked kind: each subject linked to the node that changed, read as run_as, each once, at most fanout_nodes, each write through
  the loop guard (goldens accept-98..100, refuse-98..104).
  **agg as an op tree** (15 Dec 2026, back-compatible): any op of the value's op set except the clock, over `matched` (how many nodes
  `where` holds on), `read` (how many run_as read) and `values` (the body path `take` on each matching node, in link order; a node
  without it adds none): `sum(get values)`, `max_of(get values)`, `len(unique(get values))`, `div(sum(get values), get matched)`. It
  must say `unreadable: skip`, and no count of what was left out is given. No node read: `default`. A tree that does not compute (no
  value for max_of, text in a sum, more than 10000 values): the step is refused and nothing is written; `coalesce` says another
  value. `take` copies values onto `on` as `detail` does (below).
  **Laundering through detail and where.** reduce writes what run_as reads onto `on`, where others may read it: `detail`
  copies a field's value, and `where` turns a field into a bit or a number. Whoever may read `on` learns that much of nodes they
  may not read themselves. Its author gives a reduce a run_as and a `write`/`write_detail` whose readers may know it.
