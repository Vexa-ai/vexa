# language

How a **Package** says what shall happen: when something holds, and what an **Automation**, a **Tool** and a **Mapping** do. Version 3.

- **Concern:** the text in which a **Package** says what shall happen.
- **Without it:** the installer, the API and the database would each read the same text in their own way.
- **With the others:** the `installer` writes such a text. `core/api/language`, `core/api/steps` and `core/sql/reading` read it. They ask each other nothing.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. Each side runs them for itself. Nothing stands in for a side, for that would be one more engine that reads the same text.

## When a task is done, keep the time

Boris writes a **Package** and wants the time to stand on each task that is done. Boris writes no code, but this:

```json
{"kind": "Automation", "name": "keep the time a task was done",
 "run_as": "11111111-1111-4111-8111-111111111111", "scope": "@seed:tasks:tasks",
 "trigger": {"on": "change", "kind": "Task", "field": "state"},
 "when": {"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "done"]},
 "steps": [{"op": "edit", "node": {"op": "get", "args": ["node"]}, "fields": {"done_at": {"op": "now", "args": []}}}]}
```

```
1  the installer looks whether it has this form, before anything is sent     automation.schema.json
2  Anna reads it at the install, and knows all it will ever do
3  Carl closes a task: the state changed, so the condition is worked out     golden/condition.json says what comes out
4  it says «done», so the one Step writes the time
```

Code of Boris could read what it should not, or never stop. A text in this language can be read, bounded and refused.

## The files

The forms, by which the `installer` looks at a **Package**:

- [automation.schema.json](automation.schema.json), [tool.schema.json](tool.schema.json), [mapping.schema.json](mapping.schema.json): **the whole text of one**. What a **Kind** says stands in [core/sql/packages](../../../core/sql/packages/README.md).
- [condition.schema.json](condition.schema.json): **when something holds**. The same everywhere, in a search too.
- [words.schema.json](words.schema.json): **values, operations and paths**, of which all of these are made, and the Steps that are the same in a **Tool** and an **Automation**. The list of operations stands only here.

The examples. `core/api/language` works them out in Python and `core/sql/reading` in the database, and both must come to the same:

- [golden/value.json](golden/value.json): **what comes out of a value**.
- [golden/condition.json](golden/condition.json), [golden/search.json](golden/search.json): **whether a condition holds**, and whether a search takes it.
- [golden/automation.json](golden/automation.json), [golden/tool.json](golden/tool.json), [golden/mapping.json](golden/mapping.json): texts that are taken, and such that are refused by their form.
- [golden/whole.json](golden/whole.json): texts of a right form that could still **never work**, or go past a **Setting**. No form can tell that.

## What always holds

- **Strict.** `true` is not 1, `"1"` is not 1. Numbers have an order, and texts by their letters; any other pair has none, and that is nothing.
- **Nothing is no yes.** A condition holds only when it is surely so, and `not` around what is not known is not known either. So `ne` of a field that is not there does not hold: say `missing`.
- **Data stays data.** What a person or a service sent is never read as a word of the language, whatever it looks like.
- **A repeat does nothing twice.** What an **Automation** makes has a name, a **Fact** carries the id of its event, a service is asked under one id. What would happen twice is refused when it is written.
- **What needs a new version:** a word that goes or means something else, a form that gets narrower. For a **Package** out there says the old one. A new operation, or a field that may be left out, does not.

## Doors

**A value** is plain data or `{"op": name, "args": [values]}`, and an operation may stand anywhere in plain data. No other word gets a value. What is not
there or cannot be worked out is nothing, never a guess.

| Operation | Takes | Gives |
|---|---|---|
| `add` | 2 whole numbers or more | a whole number. All numbers here are whole, at most 2^53 either way; past that it is nothing. |
| `sub`, `div`, `mod` | 2 whole numbers | a whole number. `div` goes toward zero, `mod` has the sign of the first; by 0 it is nothing |
| `len` | a text or a list | how long it is |
| `eq`, `ne` | 2 values | yes or no. `true` is not 1, `"1"` is not 1 |
| `lt`, `le`, `gt`, `ge` | 2 numbers or 2 texts | yes or no |
| `in` | a value, a list | whether it is one of them |
| `contains` | a text and a text, or a list and a value | yes or no |
| `starts_with` | 2 texts | yes or no |
| `exists`, `missing` | a value | whether it is there. An empty one, null, is there |
| `past`, `future` | a time | whether it has come |
| `if` | yes or no, a value, a value | the second or the third |
| `and`, `or` | 2 yes or no, or more | yes or no |
| `not` | yes or no | the other |
| `coalesce` | 1 value or more | the first that is there and not null. When none is, it is nothing |
| `concat` | 1 text or more | a text |
| `join` | a list of texts, a text | a text |
| `split` | a text, a text | a list of texts |
| `replace` | 3 texts | the first, with each of the second made the third |
| `to_text`, `to_int`, `to_bool`, `to_time` | a value | the same as a text, a whole number, yes or no, a time with its zone. A number is whole seconds since 1970 |
| `first_link` | a text, or anything with texts in it; and, if wanted, a list of `"host/path"` or `"*.host/path"` | the first https link that begins so. `*.` is any host under it |
| `lower` | a text | it in small letters, without the spaces around it, and each letter with its dots as one sign (NFC): one name for what people type in different ways |
| `plain_text` | a text in which **Nodes** are named, `[[Ruth Abel\|its id]]` | the same with their names alone, for whoever has no **Brain** |
| `url_host`, `email_domain` | a text | the host of an address |
| `list` | 1 value or more | a list |
| `map`, `filter` | a list, a name, a value | `map`: the value worked out for each, read as `var` of that name; null for one where it cannot be, so one bad member never takes the others with it, and `compact` leaves it out. `filter`: those for which it is surely yes |
| `pluck` | a list, a path | what stands there in each, null where nothing does |
| `unique`, `flatten`, `compact` | a list | each once; one level less; without null |
| `now` | nothing | the time of the work |
| `now_plus` | whole seconds, either way | that time. Ahead at most the **Setting** `now_plus_days`, back at most 366 days; further is nothing |
| `epoch` | a time | whole seconds since 1970 |
| `get` | a path, as a text | what stands there |
| `field` | a value, a path | what stands there in it |
| `var` | a name | the one that `map` or `filter` is at |
| `setting` | a key: `page_most`, or `meetings.ready_before` of a **Package** | what is set for whom it is done: in a **Tool** the **Group** they work in; in an **Automation** whom the **Node** is of. What a clock asks once, `every` and the `when` of `for_each`: the **Group** the **Automation** is of |

At most 64 operations and arguments in one value, at most 8 inside each other.

**A path** is names with dots, and begins with one of `inputs`, `node`, `rev`, `record`, `prev`, `fact`, `trigger`, `each`, `answer`, `steps`, `failure`, `target`, `caller`; in a
**Mapping**, with a name in what the service sent. `record.facts.<kind>.<field>` reads the newest **Fact** of that kind. No numbers, no search, no star.
`caller`, in a **Tool** alone, is the id of the person who calls it, and never of the program they call it by: so what they add can be theirs from the first moment.

**A condition** is `{"all": [conditions]}`, `{"any": [conditions]}`, or an operation that answers yes or no: `{"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "done"]}`.
At most 16 in a group, 4 groups inside each other, 1,024 arguments in all.

**A search** is judged by the database, over many **Nodes**, so it reads only `record`, and knows of it only `get`, `field`, `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`, `contains`, `starts_with`, `exists`, `missing`, `past`, `future`, `and`, `or`,
`not`, `now` and `now_plus`. Any other is refused with its name, and never taken for a no. In a **Package**, what does not read `record` is worked out before the search, by any operation. For these words the database and a run give one answer: both run
the examples of [golden/value.json](golden/value.json) and [golden/condition.json](golden/condition.json) that have no others.

### A Step

`{"op": name, …}`. **Tools** and **Automations** write the same **Steps**, with the names of the doors that do them. Each may also have `each`: `{"linked": {node, link, way, kind, where?}}` or
`{"list": value}`, done once for each. An empty list is done for none; what is not there, or is no list, is refused: 400 `invalid`. And `save_as`: a name, for its answer. A field called a value here is one; where it says **Node**, it is named in one of the ways of
[language](../../../core/api/language/README.md#which-node-what-node_said-gives).

| Step | Its fields |
|---|---|
| `make` | `within`: a **Node**, or several; in a **Tool** it may be left out, and then what is made lies in no **Collection** and is for who called it; in an **Automation** only with a name in a **Group**, where it then stands; `key`, in a **Tool** made only of inputs that are `required`, and there with `within: "my_group"` a name for all in the **Group** of who calls, only together with `bring_back`. In an **Automation** that works by a **Grant** `"my_group"` is the own **Group** of that person, and every **Node** may be named so; `body`: fields of values, with its `kind`, and in a **Tool** with every field that this **Kind** requires, none of them from an input that may be left out; `bring_back`: true, if the one at this name that has ended comes back; `picture_from`, only in a **Tool** and without `each`: `get` of an input, in which who calls gives a public https address. The Brain reads the picture there, a png, jpeg, webp or gif, and keeps it in this **Node** as the bytes of a file; `unless_like`, only in a **Tool**, without `each` and with a `name` in `body`: `{same?, but?, tied?}`. Nothing is made when it is there already: `same`: fields of which an equal value, small letters or not, means the same **Node**, asked first and only when filled in; then its `name` is looked for in `name` and in the list `also`, where a **Node** has its other names. One that has the very name is the same, unless a field of `same` differs, or `tied`: `{link, to}` says to what it must be tied and it is not. Then that **Node** is the answer, with `already`, and no **Step** of the **Tool** is done. Is there only something like it, or more than one: 409 `alike`, with the nearest five. `but`: the ids of those that it is not; only in a **Tool** too, `check` and `tell`, as in `edit`, but without `target`: nothing is made yet. `check` comes before `unless_like` |
| `edit` | `node`; one of `fields` (name to value), `places` (what stands there, what shall stand there), or `inside_only` (true or false: whether it goes out by no **Site**); `from`: what the fields must be now; `newer`: `{field, value}`, only if the value is later than that field; `check`: `[{that: condition, say}]`, over `target`: what does not hold is refused, 409 `refused`, with `say`; `tell`, only in a **Tool**: `[{when: condition, say}]`, over `target` too: what holds is told in the answer, in `told`, and it is written all the same. `say` is a text of up to 200 letters or an operation that gives one, cut at 1,000; when it gives none, a check says that it is not as it has to be, and `tell` nothing; `rev`: `get` of the version that was read before: `rev`, or in a **Tool** `inputs.<name>`. If the **Node** has a newer one, nothing is written: 409 `changed`, with the `rev` of now. One that is not there is refused too. `rev` alone is the version of `node`, and none goes with `each` |
| `link`, `unlink` | `src`, `dst`: **Nodes**; in a **Tool** `dst` may be `{own: Collection}`; `kind`: a link of a **Package**, and in a **Tool** `in` too. No link that gives a **Right**. Or `owned_by`: `src` ends when the last it is tied to so has ended. A **Tool** ties so only a **Node** that the same call makes. An **Automation** ties and unties a **Node** that its own **Account** made, to another such, or ties it to the living **Grant** of the person it is for: `dst` is `{grant: connection, of: person}`. One that a person wrote in by hand, and that was not tied yet, is left as it is |
| `add_fact` | `node`; `body`: fields of values; `source`: a value, which must begin with `review:` or `build:` |
| `end`, `bring_back` | `node`; `why`: one word |
| `act_for` | `of`: a person, as for `as` of `ask_service`, or a **Node** whose field names them, that this **Account** alone wrote (`via`, `by`); `grant`: the **Connection**. From here on the work is done for this person by their living **Grant**; without one it ends, 409 `connect_first`. Once, and not with a trigger that has a `grant`. Only in an **Automation** |
| `require` | `node`, if another than `record`; `that`: a condition, over `target` too. If it is not so, the work ends, and that is no error. Only in an **Automation** |
| `ask_service` | `connection`; `call`; `inputs`: name to value; `as`: whose **Grant**: `"self"`, an id, or a value. A value is `trigger.person` when the trigger has this Connection as its `grant`, the **Node** of a clock over each `User` with it, a person that an event of the Broker named, or `fact.fields.person` of a **Fact** `mapped`; never a field of a record, which somebody could write; `mapping`; `about`: a **Node**. Only in an **Automation** |
| `map` | `mapping`; `from`: a value out of `fact`. Only in an **Automation** that an event of the Broker started |
| `reduce` | `node`; `link`, `way`; `kind`: only linked ones of this **Kind**; `where`: a condition over `record`, each linked one in turn; `sum`: `"count"` or a value over `matched`, `read`, `values`; `take`: the path of `values`, with a sum that reads them; `unread`: `"stop"` or `"leave_out"`; `field`: where it is written; `usual`: when nothing is linked. Only in an **Automation** |
| `get_node`, `get_node_by_name`, `find`, `walk`, `ask_about` | what the door of that name takes, without `caller`. Only in a **Tool**, and never beside one that writes |
| `read_new` | what is new at a service, for an agent that follows a meeting: `node`: what it follows; `name`: what is asked, as in `ask_about`; `inputs`: `{pick}`, where in the answer the list is; `after`: `next` of the last answer, left out: from the start; `wait`: 0 to 25 seconds, 0: it answers at once. It gives `{items, after, next, total}` as soon as there is something, and with no items when the time is over. Each of `items` is as the service said it, with `id`: what stands in the field that `wakes` of the Connection names as `line`. It is the only **Step** of its **Tool**. An **Automation** has none: it does not wait, a change begins it |

**A name longer than 200 characters** is no fault: it becomes `prefix:h:` and the first 32 hex digits of the sha256 of the whole, `prefix:key`. It is the same for the **Step** that makes, the one that looks for it and a
**Mapping**, and two long names stay two. So a name may hold all it depends on, such as everybody who comes. What the core puts before a name counts as its beginning; an **Automation**'s name without `prefix` becomes `h:` and the digits.

### The three bodies

| Body | Its fields |
|---|---|
| **Automation** | `kind`, `name`, `run_as`, `scope`; `trigger`: one, or a list of at most 8; `when`: a condition; `steps`; `on_fail`: **Steps**, each alone or as `{when, step}`. They read `failure`: `status`, which is `"failed"` or `"refused"`; `reason`, the word of the refusal, such as `not_found`; `step`, its number from 0 |
| A trigger | `{on: "create", "change", "fact" or "end", kind, field?, grant?}`, and with `fact` its `fact_kind`; or by the clock `{every: seconds, or a setting}` or `{daily: "HH:MM", zone, days?}`, with `retry` or `for_each`: `{kind, when?, due?: {field, lead}, within? or grant?}` |
| **Tool** | `kind`, `name`, `description`, `input_schema`, `steps`; `on`, `when`, `needs_change`, `opens`, `like_open`; `lease`: `"take"` or `"end"`; `confirm`: true, if a person says yes first. In `input_schema` an input has `type`, `enum`, `minLength`, `maxLength`, `pattern`, `minimum`, `maximum`, `minItems`, `maxItems`, `items`; a `pattern` needs a `maxLength`, 1,000 at most, and few enough repeats that looking for it ends soon. One with `"secret": true` is never kept, so such a **Tool** has no `confirm` |
| **Mapping** | `kind`, `name`, `key`: what the service calls this one; `node`: `{within, kind, match, key?: {within, prefix}}`, where `match` is the field that holds the key; `fields`: name to value. `each`: where the list is, from `answer`; `nodes`: at most 2 more for each, `{key: {prefix}, within, kind, fields, about?}`; `max_items`; `next`: `{input, value, keep?, limit?, resume?}`; `per_person`; `carry`: names of what was sent; `write`: `"facts"` or `"fields"`; `rules`, only for fields: `{once: true}` or `{newer: field, at: value}` |

### The Fact a Mapping leaves

With `write: "facts"`, which is the usual, a **Mapping** writes a **Fact** on the **Node**, and none when the newest one of this **Mapping** there says the same, by the same **Grant** when it asks as a person: what came by a **Grant** goes with it. An **Automation** may begin by it.
Its form stands in [`fact`](../fact/README.md), under the name `mapped`: source `broker:<connection>`, body `{kind: "mapped", mapping: uuid text, request_id: uuid text, fields: {name: text, number, or yes or no}, skipped?: [name], grant?: uuid text}`.
`skipped` are the names of fields that could not be read. At most 32 of each. The source stays `broker:`: by it a **Step** knows that the person was named by the service.

No other **Fact** is left by the language. What a run did, what a service answered and how far a service was read stand in the tables `run` and `cursor`, and end by their **Settings**.

A value of a **Mapping** reads the one thing the service sent, by its own names. A value of `next` reads `answer`, `items`, `last` (the last of them) and `sent`; null, no or an empty text is the end.
`keep` is where the next time begins, so it goes with `resume`.

### Where a search may answer otherwise

The database keeps numbers and objects in its own way. No example asks these, and a condition should not hang on them:

- `to_text` of a number that is not whole, or is written as `1e20`.
- `1e3` that stands in a list or comes out of an operation: whole for the database, and not here.
- `first_link` of an object with several links: here the first as it was written, there the first by the names of the fields, the shorter name first.
- A value that takes very much work: here it ends at a million things read, there at 100,000 rounds of `map` and `filter`. Then it is nothing.

What is written as `1.5` where only a whole number can stand is refused here, before the database is asked.
