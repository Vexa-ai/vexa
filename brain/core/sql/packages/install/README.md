# install

One road for a new **Package**, its next version, an earlier one, and taking it out: first a person sees what would change, then all of it is written, or nothing.

- **Concern:** to change what is installed only as a person saw it and said yes.
- **Without it:** a **Package** could come, change or go without anybody knowing what it does, and one that fails half way would leave half of itself.
- **With the others:** what is in force, the kept versions and the forms of the **Kinds** it asks of [the folder above](../README.md), which also has the **Worker** do afterwards what was decided about people's own **Nodes**. Who keeps the **Group** it asks of
  [access](../../access/README.md). The API asks it, for the [installer](../../../../installer/README.md), in the form of the [contract](../../../../shared/contracts/package/README.md).
- **Tried alone:** the story [tests/install.txt](tests/install.txt), played by [tests/install.py](tests/install.py) with the made-up **Packages** of [tests/made_up.py](tests/made_up.py), on a database that holds `core/sql` up to here.
  [tests/test_contract_package.py](tests/test_contract_package.py) asks the API on a whole database for each install of the contract, and compares the answers. Nothing of `core/sql` is stood in for.

## Anna updates Support at Acme

Anna keeps the **Group** Acme. Support is there in version 3, and Anna has version 4:

```
1  what came?                  version 4: forty Nodes, one of them a new Tool                                1-read.sql
2  what differs?               one Tool is new, one page is another, one Automation is gone                  2-compare.sql
3  is anything in the way?     no name is taken, no rule of a Kind is broken                                 3-check-package.sql
4  and with people's Nodes?    of 40 Tickets 3 do not fit the new form: `state` is missing                   3-check-nodes.sql
5  Anna sees all this          where it would send something now, and who would see what they could not     4-tell.sql
6  Anna says yes               the same is worked out once more. Is it another by now, nothing is written    0-install.sql
7  it is written               in one piece, signed by Anna; it stands in Acme and is known by its names       5-write.sql
```

- **It is the same road each time.** To go back to version 3 is to install what was kept of it, and to take Support out is to install nothing in its place.
- **All that is in the way is said at once**, and not only the first of it.
- **People's own Nodes are not touched here.** What becomes of them is written down, and the **Worker** does it afterwards, some at a time: see [the folder above](../README.md).
- **Boris tries to change a page of Support by hand** and hears that Support brought it. Only an install changes what a **Package** brought.

## The files

Read these two with care:

- [0-install.sql](0-install.sql): **what happens in an install**, from the question to the answer; and what one file hands to the next.
- [5-write.sql](5-write.sql): **the write**, and the wall that keeps everybody else off what a **Package** brought.

Then in the order in which they work:

- [1-read.sql](1-read.sql): **what came**.
- [2-compare.sql](2-compare.sql): **how it differs from what stands**. One comparison for every road.
- [3-check-package.sql](3-check-package.sql): **what is in the way in the Packages themselves**.
- [3-check-nodes.sql](3-check-nodes.sql): **what is in the way in what people wrote**, and how much of it would not fit.
- [4-tell.sql](4-tell.sql): **what a person sees** before saying yes.

## What always holds

- A yes is to what this person saw: every **Package** as it was sent, its files too, the **Group**, what was decided, who asked, and the whole answer. Anything else is another yes.
- All it brings stands in the **Group** where it is installed, so whoever is in that **Group** sees it. It gives a **Right** to nobody but its own **Automations**, and to them only in a closed **Group** it brings.
- Two installs at one **Group** never run at the same time: the second is told so at once, and does not wait.
- An install has so many seconds as the **Setting** `install_seconds` says, and in a **Brain** without **Packages** 300. Past that nothing of it is written.
- The **Nodes** about an install, such as the **Setup**, the core writes itself, and a **Site** a person makes. A request that brings one is refused.

## Doors

For whoever writes code that calls it; to understand the folder it is not needed. There is one, and the *API* may call it. The codes are those of [core/sql](../../README.md).

### `core_install(packages json, at_group uuid, seen text DEFAULT NULL, only_these text[] DEFAULT NULL, decided jsonb DEFAULT NULL, try_only boolean DEFAULT false) returns jsonb`

The request and the answer have the form of [`shared/contracts/package`](../../../../shared/contracts/package/README.md). Here stands what the core adds to it. Its first question, what is in force, is not asked
here but of `core_packages_at` and `core_version_of` ([in the folder above](../README.md)).

| Argument | What it is |
|---|---|
| `packages` | The list of the request, at least one, all written together or none. One with `nodes` is put in. One with `back_to` is that earlier version under this number, and the core takes its **Nodes**, `uses` and `files` from what it kept. One with neither is taken out |
| `at_group` | The id of the **Group** where it then holds, and in every **Group** below. It has no usual value: "all" is said by its id like any other |
| `try_only` | Looks, and gives the answer. It is asked with `through` = `tries`: it writes too, so that it meets every refusal of the write, and the database keeps nothing of it |
| `seen` | Writes, if the difference is still the one with this number, 64 hex digits, that a look gave |
| `only_these` | Writes without a look, if only these sorts of change would happen: `new`, `changed`, `gone`, `back`, `gains`, `loses`, `misfits`. Other `rules` or `uses` of a **Package** that is there are `changed` too |
| `decided` | `{Package: {Kind: {"do": "stay" or "move" or "go", "nodes": n, "days": n}}}`. The number is that of the look. `days` goes with "go" alone. "move" needs exactly one **Kind** that takes them |

Exactly one of `try_only`, `seen` and `only_these` is given.

The `rules` of a **Package** go into its **Setup**. `@setup` in the `to` of an `in` is that **Setup**, and the other marks are those of the contract. One that names what is not there is in the way, as `needs`.

**The answer**, beside what the contract has. Every number in it counts **what the asker sees**, and there may always be others: that is so whether there are any or not, so that nobody
learns by an invented **Package** what stands in a **Group** they do not see. Those keep their old form until it is turned, and stay when their **Kind** goes:

| Key | Form | What it is |
|---|---|---|
| `node`, `said` | uuid, text | Wherever a **Node** or an **Account** is named, its id, and what it is called. No `said`: the asker may not see it, or it has no name. A **Node** of the request also has its `name` |
| `says`, `contents` | as the contract has them | Whole sentences, for a person to read. For one that is new or comes back: all of them. For one that changes: only those that are new, and those that no longer hold. One whose text moved elsewhere stands in `changes` with `text`, and not here |
| `linked`, in `changes` | number | Of a **Node** that goes: how many living **Nodes** are tied to it. Those links stay, and lead nowhere until it comes back |
| `later` | `[{package, what, node, name, said, why}]` | What moves later and not with the install: `tool`, a **Tool** that gives or takes a **Right** when it is used; `kind`, one whose **Nodes** more than their maker sees or changes; `automation`, one that goes over the **Nodes** there are, acts as the **Package** and not as a person, or is no longer brought and stays all the same, since what it made hangs on it; `account`, what every person's **Account** gets |
| `takes_away` | `[{package, kind, fields}]` | The fields a new form no longer has, which **Nodes** people wrote may still hold |
| `fit` | `[{kind, nodes, misfits, why}]` | For each **Kind** that is new or changed: how many **Nodes** there are, how many do not fit it, and what one of them misses |
| `turns` | `[{package, kind, nodes, left, by}]`, `[{package, kind, links}]` | How many become the new form, how many cannot, and by which **Automation**, if one does it; and how many links go the other way |
| `goes` | `[{package, kind, goes: {texts, nodes, ends}}]` | What a new term takes out for good, and how many **Nodes** it ends. Of a **Kind** that was here it is always told, also with nothing in it: the term takes from what the asker does not see as well |
| `left` | `[{package, kind, nodes, theirs, advice, days, takers, do, why}]` | **Nodes** whose **Kind** goes. `theirs`: those that a "go" leaves with their owners |
| `do_not_run` | `[{package, node, name, why}]` | The **Automations** that do not run at this **Group** |
| `used_below` | `[{package, packages: n}]` | How many **Packages** at **Groups** below still use what goes |
| `by` | uuid | The **Account** of this **Group**, which writes it. Who asked stands beside the **Package** |

**What may be in the way** is a word in `what`, with every reason at once:

| `what` | When |
|---|---|
| `older` | A newer version is in force, or this very one with other contents |
| `needs` | A **Package** it uses is not there in a version it can use; a name nobody answers to; or a **Package** in force that uses this one would no longer find it inside its range. There is no way round this one, going back included |
| `taken` | Any **Package** may declare a **Link** or a kind of **Fact**. In the way is a name, a **Kind**, a link's name or code, a **Fact**'s kind, an address or a declaration that is another **Package**'s; a **Kind** the core itself goes by; an **Account** that serves an **Automation** of another **Package** |
| `miswritten` | A **Kind**, a **Link**, a **Setting** or a declaration that says what it may not, or names a **Tool** or a field that is not there; a declaration under a key the Brain does not read; a declaration or a **Link** at any **Group** but "all", for it counts for everyone, or a **Connection**, for the **Broker** goes out through no other; a **Link** called as one of the core's own, such as `in`; a **Kind** that a **Tool** with `confirm` writes, without `written_by` |
| `never_runs` | An **Automation** that could never act, or never be set off; a new one that copies sealed **Nodes**, for an install makes no **Account** for that |
| `settled` | Something lies in a **Collection**, and the version changes whether each **Group** has one of its own |
| `one_provider` | A second **Connection** for one outside service |
| `keeps_word` | A **Kind** in force drops a field without naming it among the retired ones, turns a relation round or gives it another target, or stops being strict |
| `not_its_own` | It touches a **Node** that a person or another **Package** made, joins a **Group** that is not its own, or files something where whoever installs may not write |
| `left` | **Nodes** are left behind and nobody decided, or the decision is no longer true |

A look says these and does not refuse.

**It refuses**, and then nothing is written:

| Code | Constraint | When |
|---|---|---|
| `42501` | | Asked before all else: a **Group** the caller does not see |
| `VX004` | | With the detail `sign_in_again`: a Keeper of a **Group** that asks for it, "all" at first, who has not signed in just now. Not for a look |
| `VX004` | | No Keeper of this **Group**; by an **Automation**, a program or a job; by a key that only looks, for anything but `try_only` |
| `55P03` | `another_runs` | Somebody is installing at this **Group** right now, or the same person at another. Said at once, nobody waits |
| `22023` | | The request has not the form, or says none or several of the three |
| `23514` | `not_there` | To take out, or to go back in, a **Package** that was never installed at this **Group**, or a version it never had |
| `23514` | `not_kept` | `back_to` a version of which only the head is left |
| `23514` | `changed_since` | The difference is not the one that was seen |
| `23514` | `in_the_way` | Something is in the way |
| `23514` | `not_only_these` | More would happen than `only_these` names |

The constraint is the `reason` the API answers with. With the last three the detail of the refusal is the answer.

What the API must look at itself, the language of **Tools**, **Automations** and **Mappings**, it checks on the texts of the request, before it calls this door.
