# steps

Doing one **Step**, such as making a **Node**, changing a field, or asking a service. A person's **Tool** and an **Automation** that runs at night do them here, by the same code.

- **Concern:** doing what one **Step** says, the same for whoever asks.
- **Without it:** nothing that a **Package** wrote would ever be done. Were it in two places, a **Tool** could do what an **Automation** is refused, or the other way round.
- **With the others:** [tools](../tools/README.md) asks for each **Step** of a **Tool**, [runs](../runs/README.md) for each of an **Automation**. What a **Step** says is worked out by [language](../language/README.md),
  **Nodes** are read and written by [nodes](../nodes/README.md), and a service is asked by [connections](../connections/README.md). Who may do it, the database says.
- **Tried alone:** yes, without a database and a network. For [nodes](../nodes/README.md) and [connections](../connections/README.md) stands a small **Brain** of invented **Nodes** in memory,
  [small_brain.py](tests/small_brain.py), written by hand; the database is the stand-in of its [contract](../../../shared/contracts/database/README.md). The [tests](tests) do with it every **Step** in the examples of the [contract](../../../shared/contracts/language/README.md), and try what would show somebody what is not
  theirs, take something from them, write twice, or make a wrong sum.

## Anna's meeting becomes a task

Anna let the **Brain** read Anna's calendar. At night an **Automation** asks for tomorrow's meetings, and for each it makes a line in what is Anna's own:

```
1  for whom is this?              Anna, and the calendar's yes of Anna still lives      for_a_person.py
2  the calendar is asked          page by page, each question once                      ask_service.py
3  each meeting becomes a Node    found again under its name, never made twice          map.py
4  a task is made for it          in the Group Anna has for herself, and nowhere else    write.py
```

In the morning Anna opens the task and presses «Done», a **Tool** that Boris wrote:

```
5  the field is written           unless somebody changed the task since Anna read it   write.py
```

In both the database asks whether they may, at every read and at every write, and nothing here asks a second time. Three things differ:

| | A **Tool** | An **Automation** |
|---|---|---|
| In whose name | the person's own hand, as far as the **Package** of the **Tool** may go in that **Group** | by itself: its own **Account**, in one **Group** |
| When it is written | all its **Steps** together, or none | each **Step** by itself, so that another **Worker** can go on after it |
| A field whose value is not there | is left out: the person left it empty | is refused: nobody left it empty |

## The files

Read these four with care:

- [for_a_person.py](for_a_person.py): **for whom an Automation works, and by what we know it**: who that is, whether their **Grant** lives, and whether they see what began it.
- [alike.py](alike.py): **is it there already**, or something so like it that somebody should look first.
- [write.py](write.py): **how a Step writes**: making, changing, linking, saying, ending, and what ends with what.

The others:

- [one_step.py](one_step.py): **one Step, whatever its kind**. Everybody comes in here.
- [linked.py](linked.py): **all that is linked to a Node**, for a **Step** that is done once for each of them.
- [inputs.py](inputs.py): **what a Step needs before it is done**: its values, the **Nodes** it names, each read whole, the name of what it makes, the number of what it sends.
- [require.py](require.py): **is it so?** If not, the work ends, and that is no mistake.
- [ask_service.py](ask_service.py): **asking a service**, page by page.
- [map.py](map.py): **what a service said becomes Nodes**.
- [total.py](total.py): **a sum over what is linked**.

## What always holds

**A Tool**

- It may what the person who pressed it may, and no more than its **Package** may in that **Group**.
- A name for the whole **Group** means the one they work in: the **Tool** never says which **Group**.

**An Automation**

- It works in one **Group**. Which one, and what it sees and writes there, says [sql/work](../../sql/work/README.md).
- Its `scope` says what begins it, and not where it writes.
- For a person it works by their living **Grant**, and only when they see what began the work themselves. So an event that names somebody else tells them nothing.
- Whether the **Grant** lives is asked again at each question to the service and in each write. A **Grant** names the **Account** that acts, and one **Account** serves one **Package**.

**What ends with something else**

- When a calendar is disconnected, what was read from it goes with it: `owned_by` ties one **Node** to another, or to the **Grant**, and when the last owner has ended it ends too, and comes back with the first of them.
- What a person wrote in by hand, and was tied to nothing, an **Automation** leaves as it is.

**All of them**

- What is done again changes nothing: a **Node** is found under its name, a write and a question are known by their number.
- A **Step** writes all of it or nothing. Only a **Mapping** writes thing by thing: what is written stays, and is found again.
- Nothing is cut in silence. What is too much, or too long to be read whole, is refused.
- What it writes down says who wrote it: `automation:<id>`, `tool:<id>`, or `review:` and `build:` where the **Step** says so. What a **Mapping** heard is the **Fact** `mapped`, with `broker:<name of the Connection>`.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

### `one_step.do_step(step: dict, so_far: dict, who: dict) -> dict`

**`step`** is one **Step**, checked, in the form of [the contract](../../../shared/contracts/language/README.md#a-step), as `language/step.alone` gives it: without `each` and
`save_as`. Those two are the caller's, which does the **Step** once for each and keeps the answer.

**`so_far`** is what a value of the **Step** may read. A path begins with one of these words, but for `fact_from`, `made`, `now` and `settings`. All but the last two is plain
data, so another **Worker** can go on from it.

| Key | Form | What it is |
|---|---|---|
| `inputs` | dict | what was filled in, for a **Tool** |
| `node`, `rev` | uuid text and int, or None | the **Node** the work is about, and its version |
| `record`, `prev` | dict or None | its text now, and before |
| `fact` | dict or None | the body of the **Fact** that began the work |
| `fact_from` | `{"id": int, "source": text, "by": uuid text}` or None | who wrote that **Fact**. Without it no event is mapped |
| `caller` | an id, in a **Tool** | the person who calls it, also when a program of theirs does |
| `trigger` | `{"person", "grant"}` or None | `person`: for whom the work was begun, or for whom a **Step** `act_for` said it goes on, and `grant`: the id of their **Grant**, found living (`connections/grant.grant_of`). A person without a `grant` is refused |
| `each` | `{"id", "record"}`, `{"item"}` or None | the one of many this time is for. |
| `answer` | any | what the last **Step** that asked a service was told |
| `steps` | dict | name: answer, for each **Step** that said `save_as` |
| `failure` | `{"status", "reason", "step"}` or None | for a **Step** done because another failed |
| `target` | | filled in here: the **Node** this **Step** names, as it is now. What the caller puts there is not looked at |
| `made` | list of text | what this work has made so far. In a call of a **Tool** nothing is written yet, and it is `$` and a name |
| `now` | datetime with its zone | one clock for the whole work |
| `settings` | dict | name to value, for the **Group** the work is for. One that is not in it is not there, never «no limit» |

**`who`** is who acts, and for what work. None where nothing stands.

| Key | Form | What it is |
|---|---|---|
| `caller` | [`forms.Caller`](../request/README.md) | in whose name all is read and written. For a **Tool** its `tool` is that **Tool**, so the database can ask who may write a **Kind** |
| `through` | `{"kind": "Tool" or "Automation", "id": uuid text, "rev": int, "package": uuid text or None, "package_name": text, "group": uuid text}` | what they act through. `package_name` stands before a name in `my_group`: so the **Tools** and the **Automations** of one **Package** mean the same **Node**. `group`: for a **Tool** where its **Package** is installed, for an **Automation** the one this run works in |
| `work` | text | the call or the run, the place of the **Step** in it, and which of `each`. The number of every write and every question is made from it: the same `work` again writes once and asks once |
| `gather` | list or None | for a **Tool**: here the **Step** puts its operations, in the form of `nodes/write.write`, and `tools/doing.py` writes them all at once. For one that only reads it stays empty |
| `told` | list | for a **Tool** alone: what `tell` says to whoever calls |
| `need_run` | `(base)` or None | refuses, 409 `over`, when the run is no longer ours. Asked first inside each write, and before each question to a service |
| `before_write` | `(node: uuid text or None, what: list) -> dict` or None | gives the cause this write carries (`caller.automation`), and refuses a ring. `what` does not say which of `each` it is: who gives this function adds it |
| `place`, `save_place` | `(source: uuid text, node: uuid text or None) -> text or None`, and the same with a value | how far the pages of a service were read. `source` is the **Mapping** |

It gives:

| Key | Form | What it is |
|---|---|---|
| `state` | `"done"` or `"nothing to do"` | the second only from `require`: the work ends here, and that is no error |
| `why` | text or None | `not_so`, with the second |
| `answer` | any | of one that reads, what the door of its name gives, a `Waits` too. Of `make`, `{"id", "rev", "already"?}`. In a **Tool** nothing is written yet, so there it is `{"id"}` alone, with no `rev`: what a call makes gets its fields when it is made, and no `edit` of it follows. Of `ask_service`, what the service said last |
| `for` | `{"person", "grant"}`, only from `act_for` | for whom the **Steps** after it are done. Who called keeps it, and says it as `trigger` from then on |
| `made` | list of uuid text | the **Nodes** it made |
| `refused` | `{why: int}` or left out | of `map` and `ask_service`: how many things of the answer were refused, by why, while the others were written |
| `wrote` | int | how many things changed; 0 when all was so already. For a **Tool** the answer of its one write says it |

It refuses with a `Refusal`, in the words of [request](../request/README.md):

| Code | Words | When |
|---|---|---|
| 400 | `invalid` | a value is missing or has a wrong form |
| 401 | `sign_in` | the **Account** has ended |
| 403 | `not_allowed` | the caller may not |
| 404 | `not_found` | no such **Node**, or not for the caller to see |
| 409 | `changed` | somebody changed it after it was read: read again, and it may go. With the `rev` of now, when an `edit` said by its `rev` which version was read |
| | `over` | the run is no longer ours |
| | `connect_first` | no living **Grant** |
| | `refused`, `taken`, `ended`, `no_limit_set` | it holds another answer already, a condition of the **Step** is not so, or the rest as `request` says |
| 413 | `too_big` | more than one **Step** may read or write, or a **Node** too long to be read whole. Nothing is cut in silence, and no **Step** works on a part |
| 422 | `could_not_work`, `not_safe` | what was written could never work, or nothing of an answer could be written |
| 429 | `limit`, with `until` | past a limit |
| 503 | `busy`, `no_answer` | the database or the service. The same `work` later asks and writes the same |

Nothing is tried a second time here, but for a **Node** a **Mapping** finds changed under its hands. Who called decides when to come again.

### `for_a_person.by_their_grant(so_far: dict, who: dict) -> dict`

For `runs`, which reads what is linked before a **Step** is done for each of it: the same `who`, and for work that is done for a person with a `caller` by their **Grant**. The database asks at every read and write whether it still lives.

### `for_a_person.by_grant(person, grant) -> dict`

For `runs`: the fields of a `Caller` that works for this person by this **Grant**. It names no **Group**: the database finds the one they have for themselves.

### `for_a_person.living_grant(person, connection, so_far, who) -> dict`

For `runs`: the **Grant** of this person at this **Connection**, as `connections/grant.grant_of` gives it, when it lives for the **Account** that acts. Else 409 `connect_first`.

### `for_a_person.is_event(by, source, body) -> bool`

For `runs`: whether a **Fact** is an event of a service, which only the **Broker** brings.

### `inputs`: what a **Step** names

For `runs` and `tools`, which name a **Node**, read it or put a condition in the same words before any **Step** is done.

| Door | It gives |
|---|---|
| `node_at(form: dict, who: dict) -> uuid text` | the **Node** of a form of `language/target.node_said`, looked for as the caller |
| `open_node(caller, node, wants) -> dict` | the **Node** as `nodes/read.get_node` gives it, but never a part of it: one that is too long to be read whole is refused, 413 `too_big` |
| `connection_of(said, so_far, who) -> uuid text` | the **Connection** a **Step** names, by its id or its name. By its name only one that a **Package** brought |
| `searched(condition, so_far) -> dict or None` | a condition for `nodes/find`, with all worked out but `record`. None: every one will do |
| `HEAD` | what is asked of a **Node** of which only the head is needed: `{"pieces": ["body"], "fields": ["kind"]}` |
| `inputs.so_far_of(**known) -> dict` | the form of `so_far` above, with what is known already; all else is not there yet |
| `inputs.connection_name(connection, who) -> text` | the name of a **Connection**: what a **Fact** says it is from |
| `NOT_THERE` | the codes of a refusal that say of a **Node** that it is not there for this caller |
| `linked.all_linked(caller, node: uuid text, said: dict, so_far: dict) -> [{id, record}]` | every **Node** that is linked so, for an `each` with `linked`; `said` as `language/step.for_each` gives it. All or 413 `too_big`, by the **Setting** `linked_at_once` |

They refuse as `do_step` does: 400 `invalid`, 403 `not_allowed`, 404 `not_found`.

The **Settings** this folder reads, what each means and its usual value: [settings.sql](../../sql/nodes/settings.sql), the one list of them.
