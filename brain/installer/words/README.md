# words

The words a **Package** is written in. Read this to write one.

- **Concern:** the language a **Package** is written in.
- **Without it:** an editor would know none of the words, and [read](../read/README.md) would have no list to go by.
- **With the others:** it asks nobody. Every **Package** imports it, and read takes its list from here.
- **Tried alone:** nothing in it runs. Whether each word is understood, the tests of the [installer](../README.md) try.

## Carl writes Notes

Three small files, and Notes is a **Package**:

```python
# package.py
from installer.words import Package
from .models import memo
from .tools import add_memo

package = Package("Notes", "1.0.0")
```

```python
# models/memo.py
from installer.words import Field, Kind

class Memo(Kind):
    """A short note to the whole Group."""
    line = Field(max=80, required=True)
```

```python
# tools/add_memo.py
from installer.words import Field, Tool, arg, do
from ..models.memo import Memo

class AddMemo(Tool):
    """Write a memo to the whole Group."""
    line = Field(max=80, required=True)
    steps = [do.make(body={"kind": Memo, "line": arg.line}, save_as="memo")]
```

Anna installs it, and says to her agent: «tell everybody that we close at five». The agent reads the text of the **Tool**, takes it, fills in `line`, and there is a Memo.

How a Memo looks stands in `pages/memo.html`: [pages](../pages/README.md).

It looks like Python so that an editor helps to write it. But nobody runs it.

## The files

- [\_\_init\_\_.py](__init__.py): **every word, and what each of its lines means**. No **Package** can say another.

## What always holds

- `package.py` names each file, and each file each word it uses. One file takes from another by `from ..models.memo import Memo`; from another **Package** by `from library import Author`, when `uses={"Library": "^1.0"}`
  stands in the line of the **Package**.
- What is needed twice gets a name in capitals, `OPEN = ["asked", "begun"]`, and is written once.
- A word stands in the folder that is its own, so whoever looks for a **Tool** knows where. In `package.py` itself any may stand.
- A time is a `Field(time="day")`, `"moment"` or `"any"`, never a plain text: only then the later one stands later in a list.
- The text of a **Tool** is what an agent chooses by. The text of an **Automation** is its name.

## Doors

`WORDS` is the set of all of them, for [read](../read/README.md). All else here is for whoever writes a **Package**. What is said wrongly is refused with `miswritten`.

A word is a class, `class Memo(Kind):`, unless it stands here with brackets.

| Word | Stands in | Becomes |
|---|---|---|
| `Package(name, version, uses={name: range}, rules=[text])` | `package.py` | what the **Brain** keeps of the **Package** itself |
| `Kind`; `Named`, a **Kind** that brings `name`, `about`, `sources` | `models/` | a **Node** that says what its **Nodes** hold, and one that says how they are read |
| `NodeFact` | `models/` | what a **Fact** of this name holds. The **Brain** tells it and does not check it |
| `Flow` | `models/` | the stages in the **Kind**, and a **Tool** for each move that no **Tool** of its own makes |
| `Link` | `models/` | the name of a link |
| `Tool`; `Steps`, which **Tools** and **Automations** share | `tools/`; `Steps` also in `automations/` | a **Tool**; nothing by itself |
| `Automation` | `automations/` | an **Automation** |
| `Mapping` | `automations/`, `connections/` | a **Mapping** |
| `Connection` | `connections/` | a **Connection** |
| `Collection`, `Group` | `setup/` | themselves. A `Group` is where the **Automations** of the **Package** have a **Right** ([to_nodes](../to_nodes/README.md#what-always-holds)) |
| `Setting` | `setup/` | what people may set: a number, a text, a list |
| `Declaration` | `setup/` | what the **Brain** is told: what each new person gets, what waits (`waiting:<name>`), which **Kind** is work for an agent (`work:<Kind>`) |
| `Files` | `setup/` | a **Node** for each file, served at its address |
| `Outline` | `setup/` | a **Node** for each line of an indented text: countries by region, titles by field of work |

### Many Nodes out of one text

What everybody would otherwise make for themselves, a second Finland each, comes with the **Package**, a line each:

```
Northern Europe
  Finland [FI] = Suomi
```

```python
class Places(Outline):
    """The countries by region."""
    lines = text_file("world/places.txt")
    under = Within
    body = [{"kind": Place, "name": each.name}, {"kind": Place, "name": each.name, "code": each.key, "also": each.also}]
```

- Two spaces further in: tied by `under` to the line it stands under. `body` is a list, one for each step further in, or one for all.
- After `=` stand other names, parted by commas. They are one field with `many=True`.
- After `|` stands its icon. When `body` reads `each.icon`, a line without one is refused.
- After `[key]: ` stands a text, up to the end of the line, which `body` reads as `each.text`: `Founded [founded]: the year`.
- What stands in `[ ]` is its key, else its name is. By it the line is the same **Node** in the next version, and keeps what others tied to it. So whoever renames Bakeries writes `Bakery shops [Bakeries]`.
- Everybody at the **Group** sees them and may tie something to them. Only the next version changes them. A line that is taken out ends its **Node**, and the look says how many are still tied to it.

### What people may set

How early, how often, how long: whoever has the **Package** may want it otherwise than who wrote it. So no such number stands in the code:

```python
class ReadyBefore(Setting):
    """So many seconds before a meeting an agent gets ready for it."""
    usual = 24 * 3600
    least = 3600
    most = 30 * 86400
    own_value = True
    risks = "none"
```

`setting(ReadyBefore)` reads it, wherever a value stands. It is in the list of `GET /v1/setting` beside the **Brain**'s own, as `meetings.ready_before`, and is set by the same `POST`. It goes with the **Package**.

- With `own_value` a **Group** may have its own, and a person too. In a **Tool** that of the **Group** they work in holds; in an **Automation** that of whom the **Node** is of.
- The clock asks for the whole **Brain** at once. So what `every(..)` reads, and `when` in `for_each`, has no `own_value`. `due` in `for_each` is asked for each **Node**, and may read one that has.
- How long a **Kind** keeps its **Nodes** may be one too: `keep = {"ended_days": setting(RemovedKept)}`. What is older goes for good, so such a one has `least` from 1 up, `risks = "deletes"` and no `own_value`.

### What is done

**Steps** are those of [the language](../../shared/contracts/language/README.md#a-step), `do.make`, `do.edit`, `do.link` and so on, with their fields. A path begins with one of its first words, and what a **Tool** is
given is `arg`:

```python
class LendBook(Tool):
    """Lend a book to somebody and say why."""
    book = Ref(Book, required=True)
    to = Ref(Reader, required=True)
    why = Field(max=300, required=True)
    steps = [do.edit(node=arg.book, fields={"stage": "lent"}, check=[{"that": target.stage != "lost", "say": "It is lost."}]),
             do.link(Book.reader, src=arg.book, dst=arg.to),
             do.add_fact(node=arg.book, body={"kind": "lent", "why": arg.why})]
```

| It may stand there | Says |
|---|---|
| `do.link(Book.reader, src=.., dst=..)` | the link by its field. With a `Reverse` the two ends change places. An end that is an input nobody filled in: no link |
| `each=linked(node, Book.readers, where=..)`, `each=[..]` | the **Step** once for each linked **Node**, or for each value |
| `steps.book.id` | the **Node** that the **Step** with `save_as="book"` made |
| `do.link(kind=HeldBy, src=steps.deal.id, dst=caller)` | what is made is theirs who calls: `caller` is the person, also when their agent or another program of theirs calls. In a **Tool** alone |
| `do.edit(node=arg.book, ..)` | whoever calls also says which version they read, in an input `rev` that is there by itself. An older one is refused |
| `node` | the **Node** this is about: the open one, or the one that changed |
| `do.use(MakeErrand, title=..)` | the `Steps` of that name, with its places filled |

How a **Node** gets a name, so that the same thing twice is one **Node**:

| It may stand there | Says |
|---|---|
| `key=keyed(arg.a, "a text")` | the same values, the same **Node**. Not of what a **Step** of the same call makes: that has no id yet |
| `key="onboard"` | in a **Tool**: one **Node** of that name for each who calls. With `bring_back=True` beside it one that was ended comes back |
| `CHARGE(answer.id)` | the **Node** of that name, with `CHARGE = Key("group:billing/ledger", "charge")` above |
| `key=CITY(lower(arg.city)), bring_back=True` | in a **Tool**: one **Node** of that name for the whole **Group** of who calls, with `CITY = Key("my_group", "city")` above. `lower` makes one name of Turku and turku |
| `ORDER(fact.number)`, with `ORDER = Key("my_group", "order")` above | in an **Automation** that works by somebody's **Grant**: the **Node** of that name in the **Group** this person has for themselves |
| `do.act_for(of=fact.body.person, grant=GoogleCalendar)` | in an **Automation** that an event began: from here on it works for this person, while their **Grant** lives |
| `within=own(Books, of=.., grant=..)`, where `Books` is a `Collection` with `each = True` | into the one that this person has for themselves: nobody else sees it. Without `of`: into the one of the **Group** in which who calls works, and all in it see it. `scope = own(Books)`: what lies in anybody's own begins the **Automation** |
| `do.link(BelongsTo, src=.., dst={"grant": GoogleCalendar, "of": ..})` | with `BelongsTo` made of `owned_by`, in an **Automation**: it ends when the **Grant** of that person for this **Connection** ends |
| `within=Authors` | a **Node** that a **Package** brings, by its word. With a name in a **Group** an **Automation** may leave it out: what it makes stands there and is found by that name |

What begins an **Automation**:

| `trigger =` | When |
|---|---|
| `create_on(Book)`, `change_on(Book, field="stage")`, `fact_on(Book, fact_kind="moved")`, `end_on(Book)` | something happened to a Book. With `grant=` and a **Connection**: only while that **Grant** is alive |
| `every(3600)`, `every(setting(HowOften))`, `daily("07:30", zone="Europe/Berlin", days=[..])` | by the clock, with `retry=` or `for_each={"kind": Book, "when": .., "due": ..}` |

**How an agent does a job** is written in a file of its own, and goes into the job when somebody asks for it: `body={"kind": Job, "how": text_file("practices/get-ready.md"), ..}`. `text_file` takes the text of any file of
this **Package**. `work:<Kind>` then says which field holds it: [jobs](../../shared/contracts/jobs/README.md).
