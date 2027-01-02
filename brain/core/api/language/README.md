# language

The small language in which a **Package** says what shall happen. This folder says two things of such a text: can it work, and what does it come to. The questions of a **Site** are written in it too.

- **Concern:** what a text in this language means.
- **Without it:** a **Package** would bring code, and that could read what it should not, or never stop. A text in this language can be read, kept within bounds, and refused before anything is done.
- **With the others:** [nodes](../nodes/README.md) and the [installer](../../../installer/README.md) ask whether a text can work before it is kept. [runs](../runs/README.md) begins an **Automation**,
  [tools](../tools/README.md) offers a **Tool**, and [steps](../steps/README.md) does each **Step**: they ask what it comes to. [guests](../guests/README.md) takes from it how much a **Site** may ask.
  It asks nobody, and takes only the form of a no from [request](../request/README.md).
- **Tried alone:** yes, and nothing stands in for anybody, for all it needs is put in. The [tests](tests) run the examples of the [contract](../../../shared/contracts/language/README.md) on this code, and try the bounds, the
  clock, the pages of a service and what a **Site** may not ask. They need no database.

## When a task is done, keep the time

Boris makes a **Package** and wants the time to stand on each task that is done. Boris writes no code, but this:

```json
{"kind": "Automation", "name": "keep the time a task was done",
 "run_as": "11111111-1111-4111-8111-111111111111", "scope": "@seed:tasks:tasks",
 "trigger": {"on": "change", "kind": "Task", "field": "state"},
 "when": {"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "done"]},
 "steps": [{"op": "edit", "node": {"op": "get", "args": ["node"]}, "fields": {"done_at": {"op": "now", "args": []}}}]}
```

```
1  Boris sends it                      can it work? If not, Boris hears each thing that is wrong, and where   automation.py, step.py
2  Anna reads it at the install        and knows all it will ever do
3  Carl closes a task                  is `record.state` now «done»? Yes, so it goes on                       condition.py
4  the Step says «this Node»           it is Carl's task                                                      target.py
5  and it says «the time it is now»    2026-03-01T09:00:00Z                                                   value.py, functions/time.py
```

**To learn the language:** [guide.md](guide.md), with examples of a value, a condition, a **Step**, an **Automation**, a **Tool** and a **Mapping**.

## The files

Read these four with care:

- [step.py](step.py): **one Step**. What each kind of **Step** takes stands there in one table, and with it all that a **Package** can ever do.
- [target.py](target.py): **which Node is meant**, and under which name something is made.
- [links.py](links.py): **the links the Brain itself knows**, each with its number. Those that say who may do what are made from [rules.sql](../../sql/access/rules.sql), and there is no second list of them.
- [twice.py](twice.py): **what would do harm when it is done again**. A run that stopped begins again.

A value and a condition:

- [value.py](value.py): **working out a value**, within a bound.
- [functions](functions/README.md): **the operations**, one file for each subject: [compare](functions/compare.py), [numbers](functions/numbers.py), [text](functions/text.py), [lists](functions/lists.py), [time](functions/time.py), [read](functions/read.py). [What an operation is](functions/__init__.py), and how large anything may be, stands beside them.
- [check_value.py](check_value.py): **what is wrong in a value**, and the forms of names, ids and paths, of which all other checks are made.
- [condition.py](condition.py): **does it hold**, and the same made ready for a search.

The whole texts:

- [automation.py](automation.py): **an Automation**. Whether it keeps to the **Settings** is asked here, and the same of a **Mapping**.
- [trigger.py](trigger.py): **what begins it**, and when the clock does.
- [tool.py](tool.py): **a Tool**. [tool_step.py](tool_step.py): **one Step of it**, those that only read among them. [input_form.py](input_form.py): **what it asks for**, and whether looking for its pattern comes to an end.
- [mapping.py](mapping.py): **what a service said becomes Nodes**, and how its next page is asked for.
- [site.py](site.py): **a Site**, the pages somebody made for [guests](../guests/README.md), and what they may ask.

## What always holds

- **What was read is never obeyed.** A text of a person or a service that looks like an operation stays a text.
- **Nothing is guessed.** What is not there is nothing, and a condition over it does not hold. An answer that does not say whether there is more is wrong, and not the end.
- **What is checked is what is done.** The same files say whether a text can work and what comes out of it, so the two cannot differ.
- **All that is wrong is said at once**, each with its place and a plain sentence, up to a hundred of them.
- **A person is named by a service**, or found by their living **Grant**. Never by a text that somebody could write.
- **Everything ends.** A value has at most 64 parts, 8 inside each other, and reads and builds one million things. A pattern that could take very long over a text is refused.
- **Nothing here reads the database, a file or the clock.** Whoever asks puts in what is needed, so the same question has the same answer.

## To add an operation

A **Package** cannot bring one. Write it in the file of its subject in `functions/`, into the table `OPERATIONS` there. Add it to `words.schema.json` of [the contract](../../../shared/contracts/language/README.md), with a line in
its list and an example. If a search is to know it too, [core/sql/reading](../../sql/reading/README.md) must answer the same.

A check is a function of two things: what was written, and a `Place`, which knows where that stands and what may be read there. It notes what is wrong and goes on. `object_of`, `list_of` and `text_like` make such checks
from others.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed. What may be written, word for word, stands in [the contract](../../../shared/contracts/language/README.md).

**What is wrong** is a list of `{where: text, why: text}`: `where` is a path in what was written, `steps.2.value`, and `why` is a plain sentence.
An empty list: it can work. A `check_` door raises nothing, whatever is put in. Who asked refuses with this list: `nodes/wrong.py` with 422 `could_not_work`; the
installer prints it.

**`so_far`** is the form of [steps](../steps/README.md), and a path begins with one of its words. `now` is the one clock of the work: only `now`, `now_plus`, `past` and `future` read it, no path does. `settings` is
read by `setting` and `now_plus` alone, and one that is not in it is not there, never «no limit».

### A value, a Node, a condition

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `value.value_of(said, so_far: dict)` | plain data or `{op, args}`, also inside plain data | plain data. `value.NOTHING`, when it is not there or cannot be worked out: that is not the same as None, which is there and empty | never |
| `value.paths_of(said) -> list[str]` | anything that was written: a value, a **Step**, a whole body | every path in it, each once. So `runs` knows what to read before a **Step**, and `tools` whether a **Tool** needs an open **Node** (one of `node`, `rev`, `record`) | never |
| `target.node_said(said, so_far: dict) -> dict` | how a **Node** is named | one of the forms below. It does not say that the **Node** is there or may be touched | `Refusal` 400 `invalid`: the value that should name it is not there, or is no id and no name |
| `target.name_said(said, so_far: dict) -> dict` | the `key` of what is about to be made | one of the forms below | `Refusal` 400 `invalid`: what should say the name is not there, or is no name |
| `condition.search_for(condition: dict, so_far: dict)` | a condition of a search | the same condition for the database: `record` stays, all else is worked out and put in. True: no condition is needed. False: it finds nothing | never |
| `condition.holds(condition: dict, body: dict) -> bool` | a condition; the form of `so_far`, of which `record` and `now` are enough for a **Tool** that is offered | True only when it is surely so. What is not there, or cannot be worked out, is False | never |
| `condition.check_condition(condition, search: bool = False)` | a dict. `search`: it goes to the database as it is, so it reads nothing but `record`, and only by the operations a search knows | what is wrong | never |
| `condition.check_search(condition, place)` | the same with a `Place`, for one that `search_for` makes ready first | what is wrong stands in the place | never |
| `check_value.looked_through(said, look)` | what was written, and a check that takes a `Place` | what is wrong. What lies too deep is said first, and not looked through. The `installer` asks for a part of a text by it | never |

### An Automation and its Steps

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `automation.check_automation(body: dict)` | the whole body | what is wrong in it, what would do harm when it is done a second time among it | never |
| `automation.over_settings(body: dict, settings: dict)` | an **Automation** or a **Mapping** that was checked; the **Settings** below | what is wrong: more than the **Settings** allow. One that is not in `settings` counts as passed. Asked when it is written, when it is installed, and before each run | never |
| `trigger.schedule_of(trigger, now: datetime, after: datetime = None)` | one trigger or a list; the time; the time already looked at | None when no clock starts it. Else `{slot: int or None, at: datetime or None, next: datetime, for_each: dict or None, retry: int or None}`: the newest start that has come and is later than `after`, and the one that will come. `slot` is one number for one start, the same whoever asks, as `core_queue_run` takes it. It is None when none has come | never |
| `trigger.with_its_time(trigger: dict, settings: dict) -> dict` | a trigger, the **Settings** | the same with a number in `every`, when a **Setting** stands there; no number: there is no such **Setting** | never |
| `trigger.is_due(for_each: dict, so_far: dict) -> bool` | the `for_each` of a clock; `record` of one **Node**, `now`, `settings` | True: it is time for this **Node**. `when` holds, and the time in the field of `due` is at most `lead` away, and never further than the **Setting** `due_lead_seconds` | never |
| `step.for_each(step: dict, so_far: dict)` | a **Step** that was checked | None: once. `{linked: {node: a form of node_said, link: the kind of link, way: "in" or "out", kind: text, where: condition or None}}`: once for each linked **Node**, which who runs it reads. `{items: list}`: once for each of these | `Refusal` 400 `invalid`: the list is not there, or is no list |
| `step.alone(step: dict) -> dict` | the same | the **Step** without `each` and `save_as`, as `do_step` takes it | never |

### What `steps`, `runs` and `tools` take beside these

| Door | What it is |
|---|---|
| `functions.time.moment(text) -> datetime or None` | the time a text says; None when it says none. So every folder takes the same texts for a time |
| `condition.reads_the_clock(said) -> bool` | whether anything in it hangs on the time it is |
| `twice.steps_of(body: dict, part: "steps" or "on_fail")` | `[(where, Step)]`, each out of the condition it may stand in |
| `step.STEPS` | the name of each **Step** of an **Automation**: the words it needs, and those it may have |
| `step.SOURCE` | the form of a source that a **Step** may name |
| `step.WRITES_IT` | the names of those **Steps** that write the **Node** itself, and not what is tied to it or said of it |
| `links.NUMBERS` | each link the **Brain** itself knows, with its number in the database |
| `links.RIGHTS`, `links.SAY_WHO_MAY` | the names of the three **Rights**; those of every link that says who may do what, which no **Step** writes |
| `links.TIES` | `in` and `owned_by`: what files a **Node**, and what it ends with |
| `check_value.ID`, `check_value.NAME`, `check_value.CALL`, `check_value.INPUT` | the form of an id, of the name of a **Connection**, of a call of one, and of what is sent with it: what the **Broker** takes |
| `check_value.MOST_TOLD` | how many faults of one text are told |
| `check_value.is_too_deep`, `check_value.DEEPEST` | whether something has more things inside each other than any text here may have, and how many that is |
| `value.OPERATIONS` | each operation by its name; its `kind_at(number)` says what it takes there, in a word of `functions`. The `installer` holds the inputs of a **Tool** against it |
| `check_value.every_operation(said)` | each operation in what was written, those inside others too. `runs` asks by it whether a **Setting** is read |
| `target.short_name(head, name)` | the name `head:name`, or `name` alone when `head` is None; over 200 characters its short form, `head:h:<hash>` ([the contract](../../../shared/contracts/language/README.md#a-step)) |
| `target.NoId` | the `Refusal` of a value that should say which **Node** is meant and is no id: `names` are the inputs it came from, `there` whether anything was said |
| `input_form.TYPES` | what a value of each `type` of an input is |

### A Tool

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `tool.check_tool(body: dict, shared: bool = True, of_package: bool = False, required_of = …)` | the whole body; `shared`: others than its writer get it; `of_package`: a **Package** brought it, at whatever **Group**; `required_of(kind: str)`: gives the names of the fields this **Kind** requires, none for one that is not known. Without it nothing is said about them here, and the database refuses such a **Node** when the **Tool** is called | what is wrong. Some of it: it both reads and writes; it has the name of a general **Tool**; it has a secret input and waits for a yes; it asks for an input `open_rev`, by which every call says which version of the open **Node** was read; a link gives a **Right**; a name is made of an input that may be left out; a `make` lacks a field that its **Kind** requires, or reads it from such an input. When `shared` and not `of_package`: a **Step** that files something, because then others see it. One that a **Package** brought may, also when a **Group** installed that for itself: `steps` asks at each call that it goes where the caller said, or into a **Collection** each **Group** has for itself. The words of the inputs are checked too. Who calls leaves both as they are whenever it is not sure: that is the strict answer | never |
| `tool_step.reads(said: dict) -> bool` | one **Step** of a **Tool** | it only reads. `tool_step.READS` holds the names of those that do, `tool_step.WAITS` is the one that stands alone in a **Tool**: `read_new` | never |
| `input_form.may_run(pattern: str, longest: int or None) -> bool` | the `pattern` and `maxLength` of an input | True: it is sure that looking for it ends soon. Asked when the **Tool** is written, and again by `tools` before it is run | never |
| `tool.GENERAL` | | The names no **Package** may take. `tools/general.py` has a **Tool** for each | |

A **Step** of a **Tool** never invites, lets anybody in, changes **Keepers**, signs or erases, shared or not: there is no such **Step**.

### A Mapping

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `mapping.check_mapping(body: dict)` | the whole body | what is wrong | never |
| `mapping.nodes_from(answer, mapping: dict, so_far: dict, most: int) -> dict` | what the service said, from which its paths are read; a **Mapping** that was checked; `now`, `settings` and, for whose **Collection** it is, what began the work; how many at the most | the form below | `Refusal` 400 `invalid`: what began the work does not say whose **Collection** it is |
| `mapping.next_page(answer, mapping: dict, sent: dict = None) -> dict` | what the service said; `send` of the page before, None for the first | `{state: "more" or "end" or "wrong", send: {argument: value} or None, keep: text or None, why: text or None}`. `keep` is where the next run goes on, or where the next time begins: `save_place` keeps it. `"wrong"`: the answer does not say whether there is more, or the next page would be this one again. It is never taken for the end | never |
| `mapping.sent_from(kept: text or None, mapping: dict) -> dict or None` | what `save_place` kept | the same as `send`, to ask with. None: from the start | never |

### A Site

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `site.check_site(body: dict)` | the whole body of a **Site**, the pages somebody made for others | what is wrong: its form is written out in [guests](../guests/README.md). Asked at each write of one, so [guests](../guests/README.md) asks the database only questions that can be answered | never |

`site.MOST_ROWS` and `site.OPENED` are read by `guests` too: how many rows a question has at the most, and the word in a question that stands for the **Node** that is opened. `site.HTML_IN` by [nodes](../nodes/README.md): its fields with HTML in them.

### Which Node: what `node_said` gives

| Written | Given |
|---|---|
| an id, or a value that gives an id, such as `get` of `node` | `{id: uuid text}` |
| `"@seed:tasks:tasks"` | `{seed: "tasks:tasks"}`: a **Node** a **Package** brought, by its name |
| `{key, within, prefix, via?, by?}` | `{name: "prefix:key", or its [short form](#the-name-of-what-is-made-what-name_said-gives), within: one of these forms, or target.MY_GROUP, via: field or None, by: uuid text or None}`. `via`: not this **Node**, but the one its field names, and `by`: only if this **Account** wrote that |
| `{own: the Collection of a Package that says each, of?, grant?}` | `{own: one of these forms, of: one of these forms or None, grant: text or None}`: the own **Collection** of a person. Without `of`, of who called the **Tool**. With it, only while that person's **Grant** is alive, which who writes asks again in the same write |
| `{grant: name, of}`, only where a link `owned_by` of an **Automation** leads | `{grant: text, of: one of these forms}`: the **Grant** of this person for this Connection, while it lives |

### The name of what is made: what `name_said` gives

| Written | Given |
|---|---|
| a text, or a value that gives one or a whole number | `{name: text, within: None}` |
| `{key, within, prefix}` | `{name: "prefix:key", or its short form, within: a form of node_said}` |
| the same with `within: "my_group"`, in a **Tool**, and in an **Automation** that works by somebody's **Grant** | `{name: "prefix:key", within: target.MY_GROUP}`. Who does the **Step** puts the name of the **Package** before it, and finds the **Group**: the one the caller works in, or the own one of the person whose **Grant** it is |
| `{inputs: [names], field?: {input, path}}`, in a **Tool** | `{inputs: [what was filled in], field: {node: uuid text, path: text} or None}`. Who does the **Step** makes the name from this and the id of the **Tool**, so what is there already is found |

### What a Mapping makes: what `nodes_from` gives

| Key | Form | What it is |
|---|---|---|
| `write` | `"fields"` or `"facts"` | the fields go into the **Node**, or a **Fact** on it keeps them |
| `nodes` | list | for each thing in the answer, in its order: `{name: what the service calls it, prefix: text or None, kind: text, within: a form of node_said, match: field or None, fields: dict, unread: [field], once: [field], newer: {field: {field: text, at: datetime or None}}, about: a form of node_said or None}` |
| `unnamed` | int | how many had no name of their own and were passed over |
| `left_out` | int | how many were over `most`. When it is not 0, the place is not kept, so nothing is passed over for good |
| `wrong` | text or None | the answer has no list where the **Mapping** looks for it. An empty list, or none where the service says none, is right |

`unread` are fields that were there and could not be read as the **Mapping** says. `once`: written only while the field is empty. `newer`: written only when `at` is later than what stands in that other
field; without `at` it is not written. For a **Fact**, what the service sent as null is `unread` too; for a field it was left out. `match` is None for a **Node** beside the main one: it stands under its `prefix`, in the **Group** of `node.key`.

### Settings

`over_settings` holds a body to the limits of its **Group**, `now_plus` its own too; who calls reads them. The **Settings** this folder reads, what each means and its usual value: [settings.sql](../../sql/nodes/settings.sql), the one list of them.

How heavy a value may be is no **Setting**, nor is how far back `now_plus` reaches: 366 days.
