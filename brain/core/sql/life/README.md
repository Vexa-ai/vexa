# life

How something in the **Brain** ends, and how it comes back.

- **Concern:** to end a **Node** so that it can come back.
- **Without it:** what is done or wrong would stand in every list for ever, or be lost for good.
- **With the others:** who may end it, [access](../access/README.md) says; how one is made, and the **Fact** an end leaves, is of [nodes](../nodes/README.md). That one goes for good, [erase](../erase/README.md) decides, and the days that a **Package** names, in
  [packages](../packages/README.md). The API asks it for a person; `packages`, `erase`, `work` and the upkeep in [health](../health/README.md) end **Nodes** through it.
- **Tried alone:** the story of `tests/ends.txt` is played by `ends.py`, on a new database that holds `core/sql` up to this folder and nothing that comes after it. What comes before it is real: nothing stands in.

## Anna ends a task, and brings it back

Nothing is deleted when Anna presses «End»: the **Node** stays, with all that was ever done to it, and is only left out of the lists.

```
1  may Anna end it?                        Anna may change the task, so yes                       ends.sql, which asks access
2  a Fact says who ended it, and when      the task is in no list any more; its address opens it  ends.sql
3  its notes belong to the task            nobody ends them by hand: they end in the same write    ends.sql
4  Anna brings the task back               the notes come back too, in the same write             ends.sql
```

What belongs to several **Nodes** ends with the last of them, and comes back with the first. If Anna ended a note by hand, it does not come back by itself. If Anna brought one back by hand, it stays.
Of very many, a hundred go in that write and the others within a minute. A note that Anna may not see, or that Boris wrote, goes with its task all the same: the **Brain** signs that end, and Anna is told nothing of it.

A question that a person was asked ends too, when its time for an answer is over.

## The file

[ends.sql](ends.sql) is all of it: **what ends, comes back, and follows**.

## What always holds

- «all» and the **Accounts** of the **Brain** itself never end.
- A person's **Account** is ended by themselves, or by a **Keeper** of the whole **Brain** for somebody who left. What they wrote stays where it stands.
- **No Group where others may change something is left without a Keeper** when an **Account** ends. Another is named before, from those who are in it. Nobody becomes it by themselves. **«all» always needs one**, also when nobody else is in the whole **Brain**: who alone keeps it lets somebody else keep it first.
- An installed **Package** does not end with whoever installed it: it belongs to the **Group** it is installed at.
- Two who end one thing at the same moment leave one end.
- **While a Group has ended, nobody has a Right in it**, and nobody sees what stands in it, wherever else that lies. Its links stay, so once it is back all is as it was. Whoever was in it sees its name, and that it ended.
- **No Group ends by which another is kept** that nobody else keeps, and **none comes back that nobody keeps**, nor with one in it that nobody keeps. So whoever goes names a **Keeper** for a **Group** that was deleted as for one that lives: it may come back.
- **With an Account end the Groups it alone keeps and in which nobody else may change anything.** One that holds what others have elsewhere stays: if somebody is in it, it needs another **Keeper** first.
- Whoever may not see a **Node** hears that there is none.

## Doors

This is for whoever writes code that calls these functions. What holds for every folder, the codes too, stands in [core/sql](../README.md).

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_end_node(node uuid, why text) returns bigint` | API | The number of the **Fact** that says so, which is `node.ended` from then on. NULL: it had ended already, and nothing is written. What belongs to it alone ends with it, as far as the caller may end that themselves. `why` stands in that **Fact** | `42501` the caller does not see it. `VX004` they may not end it. `23514` it is «all» or an **Account**; DETAIL `last_keeper` |
| `core_stayed(node uuid) returns int` | API | How many **Nodes**, of those the caller sees, belong to nothing any more that lives, and live on: whoever ended this one may not end them. Of one that came back, for whoever may end it: how many **Groups**, in it or come back with it, stayed ended, for nobody keeps them, seen or not | |
| `core_bring_back(node uuid, why text) returns bigint` | API | As above. NULL: it had not ended, and whoever sees it hears just that. A **Group** in it that nobody keeps any more stays ended, with all in it | as above |
| `core_end_account(person uuid, keepers jsonb DEFAULT '{}') returns bigint` | API | Ends the **Account** of a person, and gives each of these **Groups** its **Keeper** in the same write. A **Group** in which nobody else is stays as it is, without one, and the limits set there end: nobody is left to lift them. Where whoever ends the **Account** of somebody else may not lift them, the end is refused. Nor do they name themselves. A **Group** that ends with the **Account** keeps its limits. `keepers`: `{"<Group>": "<who keeps it from now on>"}`. NULL: it had ended already | `42501`, `VX004` neither the person nor a **Keeper** of the **Brain**, just signed in. `23514` DETAIL `not_there`: that one is not in the **Group**, or it needs none; `last_keeper` |
| `core_may_take_over(person uuid) returns TABLE ("group" uuid, account uuid, group_name text, account_name text)` | API | Who could keep each **Group** that needs another **Keeper** before this **Account** ends, one that was deleted too. `account` NULL: nobody is there, and it needs none, but for «all»: there somebody is asked in first. So for the person themselves. To whoever ends the **Account** of somebody else only a **Group** that stops the end is told, and NULL says that they can name nobody there. The names: for the person themselves alone | as above |
| `core_end_owned(parts uuid[], most int, judged boolean DEFAULT false) returns int` | inside | How many of these **Nodes** ended, or came back, with their owners, as far as whoever did that to the owner may do it to them. `judged`: the caller has asked that already. As many as `most`: there may be more. Which are to be looked at, [`work/owned.sql`](../work/owned.sql) knows from the news | |
| `core_end_late(most int) returns int` | inside | How many questions ended because nobody answered in time: **Nodes** of the **Kind** `Waiting` whose `until` is past. As many as `most`: there may be more | |
| `core_end_do(node uuid, why text, because bigint DEFAULT NULL) returns bigint` | inside | Ends it and asks nobody who they are: whoever calls it has asked. `because`: the **Fact** that decided it | `23514` it never ends, or a **Group** needs another **Keeper** first, DETAIL `last_keeper` |
| `core_name_keepers(person uuid, keepers jsonb) returns void` | inside | Gives each of these **Groups** of this person its **Keeper** from now on, takes away a limit set there for them if whoever acts may lift it, and asks nobody who they are: whoever calls it has the lock and has asked. `keepers`: as in `core_end_account` | `23514` DETAIL `not_there`: it needs none, or that one is not in it |
| `core_unend_do(node uuid, why text, ended bigint, because bigint DEFAULT NULL) returns bigint` | inside | Undoes this end, and asks nobody either. NULL: `ended` is not the end the **Node** has now | |
| `core_take_away(goes uuid[]) returns void` | inside | Takes these **Nodes** away for good, with their links and all that hangs on them. Whoever calls it has the lock of filings alone (`core_lock_first`) and has judged that they go | |
