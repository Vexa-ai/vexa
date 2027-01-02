# To write in this language

From a value to a whole **Mapping**, each by an example. Every operation and every **Step** with its words, and how much is allowed, stand in [the contract](../../../shared/contracts/language/README.md#doors) and not here.

## A value

A value is what a **Step** writes, compares or sends. It is plain data, or it is worked out by an operation.

```json
"open"
{"op": "get", "args": ["record.title"]}
{"op": "concat", "args": ["Call ", {"op": "get", "args": ["record.name"]}]}
```

An operation is an object with `op` and `args` and nothing else. It may stand inside another one, and anywhere in plain data.

### What it may read

`get` takes a path: names with dots. Its first name says where to look.

| First name | What stands there | Where |
|---|---|---|
| `record`, `node`, `rev` | the **Node** the work is about: its text, its id, its version | everywhere |
| `prev` | its text before the change. Not there where somebody in the **Group** it works in only sees the **Node**: then nobody may recall it | **Automation** |
| `fact` | the **Fact** that began the work | **Automation** |
| `trigger` | `trigger.person`: for whom it began, when the trigger has a `grant` | **Automation** |
| `inputs` | what was filled in | **Tool** |
| `each` | the one of many this time is for: `each.id` and `each.record`, or `each.item` | a **Step** with `each` |
| `steps` | what an earlier **Step** kept with `save_as`: `steps.<name>` | a later **Step** |
| `answer` | what the service said last | a later **Step** |
| `target` | the **Node** this **Step** changes, as it is in that very write | `edit`, `require` |
| `failure` | `failure.status`, `failure.reason`, `failure.step` | `on_fail` |

In a **Mapping** a path begins with a name in what the service sent. The newest **Fact** of a kind is read too: `record.facts.called.at`.

### When there is nothing

What is not there, or cannot be worked out, is nothing. It is never guessed, and it is not the same as null, which is there and empty.

- A field of a new **Node**, or an input of a service, is left out. The rest is written.
- A word of a **Step** that reads, such as `words` or one way of `linked` in `find`, is not asked: what the person did not fill in narrows nothing.
- A name, an id, a time to compare by: the **Step** is refused.
- A condition: it does not hold.

`coalesce` gives the first that is there: `{"op": "coalesce", "args": [{"op": "get", "args": ["record.nickname"]}, "no name"]}`.

### A list

`map` and `filter` go through a list. The name in the middle stands for the one they are at, and `var` reads it.

```json
{"op": "map", "args": [{"op": "get", "args": ["record.people"]}, "person",
                       {"op": "field", "args": [{"op": "var", "args": ["person"]}, "email"]}]}
```

Where nothing comes out for one of them, `map` puts null there; `compact` leaves it out.

## A condition

It says when something holds: when an **Automation** goes on, when a **Tool** is offered, what a search finds.

```json
{"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "done"]}
```

It is an operation that says yes or no, or a group of them: `{"all": [...]}` or `{"any": [...]}`. `and` and `or` say the same inside one operation, for `if` or `filter`. A group holds more: each of its members may be as large as one value.

```json
{"all": [{"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "open"]},
         {"any": [{"op": "missing", "args": [{"op": "get", "args": ["record.due"]}]},
                  {"op": "past", "args": [{"op": "get", "args": ["record.due"]}]}]}]}
```

### It holds only when it is surely so

A field that is not there is not known. A comparison with it does not hold, and `not` around that does not hold either. So:

| To say | Write |
|---|---|
| the field is not `done`, and it is there | `ne` |
| the field is not `done`, or is not there | `{"any": [missing …, ne …]}` |
| the field is not there | `missing`. Null is there: `eq` with null |

A number is no text: `5` is not `"5"`. Texts are ordered by their letters, so times are compared with `past`, `future` or `epoch`. As texts only when both are written in the same form, `2026-03-01T09:00:00Z`.

### In a search

The database judges each **Node**, so `record` is the **Node** that is searched, also in a **Tool** that has another one open. What else is read, such as `inputs`, is worked out before.
Of the `record` a search knows only the plain words, and any other is refused by its name. A search that is sent from outside reads nothing but `record`.

In the last seven days, where `at` was written by `now` or `to_time`, so that all times have one form:

```json
{"all": [{"op": "past", "args": [{"op": "get", "args": ["record.at"]}]},
         {"op": "ge", "args": [{"op": "get", "args": ["record.at"]}, {"op": "now_plus", "args": [-604800]}]}]}
```

## A Step

A **Step** is one thing that is done. `op` says what, the other words say with what. A **Tool** and an **Automation** write alike.

```json
{"op": "edit", "node": {"op": "get", "args": ["node"]}, "fields": {"done_at": {"op": "now", "args": []}}}
```

In how many ways the **Node** can be named, says [the page of this folder](README.md#which-node-what-node_said-gives).

### make

Give it a `key`: the same name is the same **Node**, so what comes twice makes nothing new.

```json
{"op": "make", "within": "@seed:tasks:tasks", "key": {"key": {"op": "get", "args": ["fact.event_id"]}, "within": "@seed:tasks:group", "prefix": "task"},
 "body": {"kind": "Task", "title": {"op": "get", "args": ["fact.title"]}}}
```

What has a name in a **Group** stands there. An **Automation** may leave `within` out then: it lies in no **Collection**, and is found by its name.

What has that name and has ended stays ended. With `"bring_back": true` it lives again: a person who left and is added anew is the same one, with all that is known of them.

Once for the same inputs of a **Tool**: `"key": {"inputs": ["title"]}`.
These inputs are `required`: with one left out, one thing would be found under the name of another. So is an input that fills a field which the **Kind** requires. One that may be left out goes into a name only with a text that stands for it: `{"op": "coalesce", "args": [{"op": "get", "args": ["inputs.again"]}, ""]}`.

A **Tool** gives a name for the whole **Group** of who calls it with `"within": "my_group"`. It is for what is one for everybody, such as a town, a title or an industry: whoever makes it, by whichever **Tool** of the **Package**, gets the same **Node**.

```json
{"op": "make", "key": {"key": {"op": "get", "args": ["inputs.code"]}, "within": "my_group", "prefix": "town"}, "bring_back": true,
 "body": {"kind": "Town", "code": {"op": "get", "args": ["inputs.code"]}, "name": {"op": "get", "args": ["inputs.name"]}}, "save_as": "town"}
```

- Everybody in the **Group** may change it from the first moment, so it needs no **Collection**. Nobody takes it from the **Group** again.
- `bring_back` goes with it: one that is there is given back as it is, and the other **Steps** are done.
- The name counts letter by letter: `Turku` and `turku` are two. A code that others gave, such as that of a country, is the best name; of a name that people type take `lower`.
- Whoever works in no **Group** has it for themselves.

An **Automation** says the same of the own **Group** of the person for whom it works, which nobody else sees. It works for one when its trigger has a `grant`, or after the **Step** `act_for`. Every **Step** may name there what it reads or changes, too:

```json
{"op": "edit", "node": {"key": {"op": "get", "args": ["fact.number"]}, "within": "my_group", "prefix": "order"}, "fields": {"sent": true}}
```

In a **Tool** three more words:

- `unless_like`: `{"but": {"op": "get", "args": ["inputs.not_these"]}}`. When one of the same name is there, it is the answer and nothing is made. When there is only something like it, whoever calls is asked.
- `check`: as in `edit` below, asked before anything is made. It reads `inputs`, and no `target`.
- `tell`: `[{"when": condition, "say": "It has no picture yet."}]`. It is made all the same, and whoever calls reads the sentence in the answer, in `told`. In `edit` too.

### act_for

An event of a service begins a run for nobody: the service knows its own customers, and not ours. So the **Automation** first finds the person, and then says for whom it goes on:

```json
{"op": "act_for", "of": {"op": "get", "args": ["fact.body.person"]}, "grant": "google_calendar"}
```

- `of` is a person whom an event of a service or the **Broker** named, or whom a **Node** names that only this **Automation** wrote. `grant` is the **Connection**.
- It goes on only when this person has a living **Grant** for this **Automation**; else the run ends, and says so. Whoever an event names is believed in nothing without it.
- From there on it reads and writes what this person may, and the **Brain** asks at each time whether the **Grant** still lives. What lies in the **Group** of the **Package** it reads before.
- Once in an **Automation**, and not where the trigger has a `grant`: that one works for somebody from the beginning.

### edit

It changes `fields`, or a piece of a text with `places`: `old` must stand there once. Or it says `inside_only`, true or false: whether the **Node**, with all that lies in it, goes out by no **Site**. A field is emptied with null. Null is there: whoever asks for it later asks `eq` with null, and not `missing`.

- `from`: what the fields must be now. Otherwise the **Step** is refused.
- `newer`: `{"field": "said_at", "value": …}`. Only when this time is later than the one that stands there, so an old event changes nothing.
- `check`: `[{"that": condition, "say": "It is closed."}]`. The sentence is what the person hears. It may be worked out, `{"op": "concat", "args": ["Not closed: ", …]}`.
- `rev`: `{"op": "get", "args": ["inputs.rev"]}`, the version that whoever calls has read. When somebody changed the **Node** since, nothing is written and the answer is `changed`: read it again. So nobody writes over
  what they have not seen. The version of the open **Node** is `rev`.

In these `target` is the **Node** as it is in that very write, so counting up is safe: `{"op": "add", "args": [{"op": "get", "args": ["target.count"]}, 1]}`.

### Once for each of many

```json
{"op": "edit", "node": {"op": "get", "args": ["each.id"]}, "fields": {"state": "open"},
 "each": {"linked": {"node": {"op": "get", "args": ["node"]}, "link": "Blocks", "way": "out", "kind": "Task"}}}
```

`way` is `out` for links from this **Node**, `in` for those to it. `where` takes only some of them. One run goes through 500 at the most, the **Setting** `linked_at_once`: with more the **Step** is refused with this number, and nothing is done for a part of them.
Or for each member of a list: `"each": {"list": value}`, read as `each.item`. An empty list does nothing; what is not there, or is no list, is refused.

### What ends with something else

A link `owned_by` ties the life of one **Node** to another: when all that it is tied to has ended, it ends too, and comes back with the first of them. A **Site**, and what a **Site** shows, comes back by a person's hand alone. So what was read from a calendar goes when the calendar is disconnected:

```json
{"op": "link", "kind": "owned_by", "src": {"op": "get", "args": ["node"]}, "dst": {"grant": "calendar", "of": {"op": "get", "args": ["fact.fields.person"]}}}
```

- An **Automation** ties only what its own **Account** made, to another such **Node** or to the **Grant** of the person it is for.
- What a person wrote in, and was tied to nothing yet, is left as it is.
- What shall stay whatever happens to the others is tied to itself, such as a meeting that has begun.
- A **Tool** ties only what this very call makes.

### An answer for later

`"save_as": "stars"` keeps what a **Step** made or was told. A later one reads `steps.stars`.

## An Automation

When something happens, and if something holds, it does its **Steps**. The task of Boris on [the page of this folder](README.md) is one.

`run_as` is the **Account** it acts by, with only the **Rights** that one has. `scope` is the **Collection** where what begins it lies: it does not say where it writes.

### What begins it

| Trigger | Begins when |
|---|---|
| `{"on": "create", "kind": "Task"}` | such a **Node** was made |
| `{"on": "change", "kind": "Task", "field": "state"}` | this field changed; without `field`, any |
| `{"on": "fact", "kind": "Task", "fact_kind": "called"}` | such a **Fact** was written on one |
| `{"on": "end", "kind": "Task"}` | one ended |
| `{"every": 3600}` | each full hour. The number may be a **Setting**: `{"op": "setting", "args": ["calendar.as_it_changes"]}` |
| `{"daily": "09:00", "zone": "Europe/Lisbon", "days": [1, 2, 3, 4, 5]}` | at that time of that zone. Monday is 1 |

A list of 2 to 8 begins it by any of them, with at most one clock among them.

A clock goes over **Nodes** with `for_each`, and does the **Steps** once for each. Here fifteen minutes before a date:

```json
{"every": 300, "for_each": {"kind": "Task", "due": {"field": "due", "lead": 900}}}
```

Without `for_each` it may only ask a service. `retry` asks once more after so many seconds when that failed.

### When it is done again

A run that stopped begins again at its first **Step**, and a service may send an event twice. Nothing may happen twice by that, and it is checked when the **Automation** is written:

- `make` has a `key`.
- `add_fact` says which event it is about: `"event_id": {"op": "get", "args": ["fact.event_id"]}`.

### When it fails

`on_fail` is done once, when the run has failed. A **Step** may stand under a condition there:

```json
"on_fail": [{"when": {"op": "eq", "args": [{"op": "get", "args": ["failure.status"]}, "failed"]},
             "step": {"op": "edit", "node": {"op": "get", "args": ["node"]}, "fields": {"stuck": true}}}]
```

`failure.status` is `failed`, when something broke or did not answer, or `refused`, when it may not be. `failure.reason` is the word of the refusal, such as `not_found`; `failure.step` counts from 0.

`require` is no failure: when it does not hold, the work ends there. An `edit` is refused when a value of its `fields` is not there: an **Automation** has nobody who left it empty.

### For a person

Four things are done only for a person whom a service named, so that no text somebody wrote can name another: `map` reads only an event of a **Connection** (`"fact_kind": "hook"`). What is put into a person's own **Collection**,
what is tied to their **Grant**, and a service that is asked `as` a person, go with such an event, or with the **Fact** `mapped` and `fact.fields.person`, or with a trigger that has the same `grant`,
for `as` the Connection that is asked: then the person is `trigger.person`, whom the **Brain** finds itself at each run, as long as their **Grant** lives.

An **Automation** that works by somebody's **Grant** sees and writes what that person does, and it needs no **Right** in their own **Group** for it. What it makes stands there, under names with `"within": "my_group"`. One that an event begins says for whom by the **Step** [`act_for`](#act_for). No **Step** gives a **Right**.

What it writes for a person begins the other **Automations** of its **Package** that have the same `grant` in their trigger, and never itself.

## A Tool

A person or an agent calls it, and it acts by their **Rights**, never by its writer's. All its **Steps** are one write: all of it happens, or nothing.

```json
{"kind": "Tool", "name": "close_task", "description": "Close the open task.",
 "on": "Task", "when": {"op": "ne", "args": [{"op": "get", "args": ["record.state"]}, "done"]}, "needs_change": true,
 "input_schema": {"type": "object", "properties": {"why": {"type": "string"}}, "required": ["why"]},
 "steps": [{"op": "edit", "node": {"op": "get", "args": ["node"]}, "fields": {"state": "done", "why": {"op": "get", "args": ["inputs.why"]}}}]}
```

Whose a new thing is, a link says: `{"op": "link", "kind": "held_by", "src": …, "dst": {"op": "get", "args": ["caller"]}}`. `caller` is the person who calls, also when their agent does.

It either reads or writes. One that reads has **Steps** with the names of the doors that read: `find`, `get_node`, `walk`, `ask_about`.

```json
{"op": "find", "kind": "Task", "where": {"op": "eq", "args": [{"op": "get", "args": ["record.owner"]}, {"op": "get", "args": ["inputs.owner"]}]}, "most": 20}
```

`linked` finds by links, said from what is found: here people whose company lies in one of the places that were filled in, or in something that lies there.

```json
{"op": "find", "kind": "Person", "linked": [{"to": {"op": "get", "args": ["inputs.places"]}, "steps": [{"kind": "works_at"}, {"kind": "within", "upto": 5}]}]}
```

Every way of `linked` must be there. Where one is enough, they stand in an `any`: who lives in one of the places, or works for a company there.

```json
{"op": "find", "kind": "Person", "linked": [{"any": [
  {"to": {"op": "get", "args": ["inputs.places"]}, "steps": [{"kind": "lives_in"}, {"kind": "within", "upto": 5}]},
  {"to": {"op": "get", "args": ["inputs.places"]}, "steps": [{"kind": "works_at"}, {"kind": "within", "upto": 5}]}]}]}
```

One can wait, and stands alone: `read_new`, for what a service says, such as the words of a meeting that goes on. It answers as soon as there is something, and `next` of its answer is `after` of the next call. Each line has an `id`, by which it can be named later. With `"wait": 0` it only looks, and answers at once.

```json
{"op": "read_new", "node": {"op": "get", "args": ["inputs.meeting"]}, "name": "transcript.by_id", "inputs": {"pick": "/segments"},
 "after": {"op": "get", "args": ["inputs.after"]}, "wait": 25}
```

### What it says of itself

| Word | Meaning |
|---|---|
| `on` | the **Kind** of the open **Node** it is for. `Node`: any. With it, `edit` changes only the open one |
| `when` | it is offered only while the open **Node** is so |
| `needs_change` | only to who may change the open **Node** |
| `like_open` | inputs that must name another **Node** of the same **Kind** |
| `opens` | true: the first answer is open afterwards. A field: the **Node** that field names |
| `confirm` | a person says yes first |
| `lease` | `take`: the caller takes the job that the first **Step** edits; `end`: gives it back. Not with `confirm` |

No group in the `pattern` of an input is repeated: `[a-z.]+` and not `([a-z]+\.)*`, and the longer the text may be, the fewer repeats it may have.

### What it can never do

- Tie by `owned_by` what is there already. A **Node** it makes itself it may tie, `{"op": "link", "kind": "owned_by", "src": get of steps.<name>.id, …}`: that one ends when the other does.
- Give a **Right**, take one back, invite somebody, sign or erase. There is no such **Step**.
- Have the name of a **Tool** that everybody has, such as `find` or `write`, or an input `open_rev`: by that name every call says which version of the open **Node** was read.
- File something, when others call it and no **Package** brought it: they would put it before eyes its writer chose.
  A **Tool** of a **Package** may. When the **Group** installed that for itself, it files only where the caller said, or in a **Collection** that each **Group** has for itself.

## A Mapping

A service answers with its own words. A **Mapping** says which **Node** each thing becomes.

```json
{"kind": "Mapping", "name": "meetings of a calendar",
 "each": "answer.items", "key": {"op": "get", "args": ["id"]},
 "node": {"within": "@seed:tasks:meetings", "kind": "Meeting", "match": "event_id"},
 "fields": {"title": {"op": "get", "args": ["summary"]},
            "at": {"op": "to_time", "args": [{"op": "get", "args": ["start.dateTime"]}]}}}
```

The answer `{"items": [{"id": "e1", "summary": "Plan", "start": {"dateTime": "2026-03-01T10:00:00+01:00"}}]}` gives one **Node** `Meeting` with `event_id` "e1", and
`{"title": "Plan", "at": "2026-03-01T09:00:00Z"}`.

- `each` is where the list is. Without it the answer is one thing.
- `key` is what the service calls this one. The same is the same **Node** the next time.
- `match` is the field that holds it.
- A value reads the one thing, by the names of the service.

What the service left out is left out, and so is what is there and cannot be read. A **Fact** names those fields under `skipped`.

### Facts or fields

As usual the fields go into a **Fact** `mapped` on the **Node**, which an **Automation** may begin by. With `"write": "fields"` they go into the **Node**, and `rules` may guard them:

```json
"write": "fields",
"rules": {"title": {"once": true},
          "at": {"newer": "at_said", "at": {"op": "to_time", "args": [{"op": "get", "args": ["updated"]}]}}}
```

`once`: only while the field is empty. `newer`: only when that time is later than the one in the field `at_said`, which is then written too.

### More pages

`next` says how the next page is asked for. Its value reads `answer`, `items`, `last` (the last of them) and `sent` (what this page was asked with). Null, no, an empty text, or a field that is
not there: this was the last.

```json
"next": {"input": "pageToken", "value": {"op": "get", "args": ["answer.nextPageToken"]}}
```

By counting: `{"op": "add", "args": [{"op": "coalesce", "args": [{"op": "get", "args": ["sent"]}, 0]}, {"op": "len", "args": [{"op": "get", "args": ["items"]}]}]}`, inside an `if` that says when to stop.

With `"resume": true` the place is kept, so another run goes on from it. `keep` is where the next time begins, once all was read; without it, from the start.

### For each person

`"per_person": true`: it was asked by a person's **Grant**. Then the **Brain** itself writes who it was, as `person`, and about what, as `on`. `carry` names what was sent and belongs into the fields too.

### More than one Node

`nodes`, at most 2, are made beside the main one for each thing, each under a name of its own `prefix`. `about` links it to another **Node** by name.
