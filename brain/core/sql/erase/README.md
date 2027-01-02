# erase

How a person erases themselves, for good: what goes with them, and what stays with others.

- **Concern:** to let somebody leave for good.
- **Without it:** nobody could take back what they wrote here, and an ended **Account** would keep it for ever.
- **With the others:** what becomes of the **Groups** somebody keeps it asks of [life](../life/README.md), which ends the **Account** too; who could change something, of [access](../access/README.md); what is installed, of [packages](../packages/README.md); that no run names them any more it leaves to [work](../work/README.md).
  The API asks it: for the person, and, when the day has come, for the **Worker**.
- **Tried alone:** by one story, on a new database up to this folder ([tests](tests/README.md)). What comes before it is real: nothing stands in, and no **Package** is installed.

## Anna goes, and Boris stays

Anna wrote private notes, and a plan that Boris works on too. Anna made a **Group** with Boris, and commented on a text of Boris.
If everything Anna ever made went, Boris would lose the plan. If nothing went that others have seen, Anna could never leave. So each thing is asked: may somebody else change something where it is?

```
1  Anna asks                            written down, with the day                                       ask.sql
2  the day has come                     the Account is stopped. Boris keeps the Group: Anna said so     erase.sql
3  it begins                            Anna's name goes. From here on there is no way back             erase.sql
4  Anna's comment on Boris's text       it goes; the text of Boris stays, and says «something went»     erase.sql
5  whose is what?                       notes: in Anna's own Group, they go. The plan: in Boris's too   what.sql
6  Anna's Account                       stays as an empty line, so what Anna changed has an author      erase.sql
```

## The files

Read these two with care. What they take cannot be brought back:

- [what.sql](what.sql): **what goes**.
- [erase.sql](erase.sql): **the erase itself**: stopping the **Account**, then piece by piece, however much there is.

The other is short to understand:

- [ask.sql](ask.sql): **asked for, taken back, and whose day has come**. Here too: which **Groups** need another **Keeper** first, and which go.

## What goes and what stays

- **A Node goes** when it is in no **Group** where somebody else could change something. Whoever could only see it loses it. Their programs count as they do; an **Automation** and a service outside are nobody.
- **So does a Group** in which nobody else could change something, with everything in it. Whoever sees there is told its name and the day, from the moment it is asked for.
- **A Node in a Group where others work stays**, whoever wrote it: it is of that **Group**. So does one that stands in the person's own **Group** and lies in such a one: it goes once it lies there no more. Until then that **Group** stays around it, closed, without its name and with nobody in it.
- **What stood in a Group they had deleted goes**, wherever else it lies.
- **A Group where others work needs another Keeper first.** The person names one; nobody becomes it by themselves. Until then the erase does not begin.
- **A name goes with the Group** in whose names it stood. The **Node** it led to is found by its other names, or by its id.
- **A limit for them goes**, or for a **Group** of theirs, in whichever **Group** it was set.
- **A limit they set goes with the Group** that goes with them, for nobody is left who could lift it: whoever was limited there may again do what the **Keepers** of the **Groups** inside gave them. One for a **Package** stays.
- **A Package stays** wherever it is installed at a **Group** that stays, whoever installed it.
- **What an Automation keeps about them goes**, such as which user of a service they are: the **Automation** made it as itself, it names them and nobody else, and it stands where no person works. No **Automation** has to run for that.
- **What somebody paid stays in the books**: a **Package** may say so of a **Kind** of its own, `erase.keep:<Kind>`.
- **What they wrote elsewhere goes**, but for the **Facts** that say what was changed: these name the empty **Node**. What they wrote into the text of somebody else's **Node** stays there.
- **An Automation of somebody else** that is at work goes on after its last **Step**. If it kept the id of something that goes, it ends as failed, `erased`.

## What always holds

- **Nobody erases anybody but themselves**, and no program, agent or **Automation** can ask for it.
- **Once begun it goes through to the end.** Anna has a week to think again, and until it begins the **Account** can be opened. Then some hundred **Nodes** go in one write, and the next in another: each is whole by itself,
  so one that is cut off is as if it had not been, and the next turn goes on there. The others write in between.
- **Nobody sees what is half gone.** Anna's name goes with the beginning, then what Anna said; what was Anna's alone nobody else could see before. Each **Node** is judged when its turn comes: if the plan was taken out of Boris's
  **Group** meanwhile, it goes, and if it was shared there in time, it stays.
- **It says how much went.** The last **Fact** on the empty **Node**, `erase.done`, has the number.
- **The Brain is never without a Keeper.** The last one names another first, and whoever asked to be erased counts as gone already.
- **Whoever is erased never comes back in.** The **Account** stays, ended and empty.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

What holds for every folder of `core/sql`, the codes too, stands in [its page](../README.md). All but the last two are about the caller, so none takes an **Account**. All but the last one are for the API.

| Door | Gives | Refuses |
|---|---|---|
| `core_ask_erase(keepers jsonb DEFAULT '{}') returns void` | asked for already, the first day stands. `keepers`: who keeps which **Group** from now on, as in `core_end_account` | `42501` not by the person's own hand: a program, a job, an **Automation**, a machine key. `VX004` with DETAIL `sign_in_again`. `23514` with DETAIL `last_keeper`: a **Group** needs another **Keeper** first; or `under_way` |
| `core_take_erase_back() returns void` | nothing asked for: nothing happens | `42501` the same. `23514` with DETAIL `under_way` |
| `core_erase_of() returns TABLE (state text, due timestamptz)` | one line: `none`, `waiting` or `under_way`, and the day | `23514` not an **Account** |
| `core_erase_needs_keepers() returns TABLE ("group" uuid)` | the caller's **Groups** that need another **Keeper** first. One who asked to be erased before them counts as gone | `23514` not a person |
| `core_groups_going() returns TABLE ("group" uuid, name text, due timestamptz)` | the **Groups** the caller sees that go with somebody who asked to be erased, and the day | `42501` not by the person's own hand |
| `core_stop_first(stop boolean) returns void` | stopped, the **Account** can do nothing but this erase. False opens it again, and it is due anew a day later.  | `42501` not as `erase`, or not a person's **Account**. `23514` none is due; with DETAIL `last_keeper`; with DETAIL `begun`: there is no way back |
| `core_erase_begin() returns void` | begun: their name is gone, and nobody gets into a **Group** they are alone in any more. Asked again, nothing happens | `42501` the same. `23514` not asked for, not due, or not stopped first |
| `core_erase_words(most int) returns boolean` | of what they said on **Nodes** that stay, the next `most` are gone. True: there is more | `42501` the same. `23514` it has not begun, or is done |
| `core_erase_piece(most int) returns boolean` | the next `most` of their **Nodes** were gone through: they are gone, or stay. True: ask again | the same |
| `core_erase_self() returns void` | the rest is gone, and it is done. It takes whatever the two above have left, so it is asked last | the same |
| `core_erases_due(most int) returns TABLE (account uuid, begun boolean, seconds bigint)` | whose day has come and whose erase is not done, the soonest first. `seconds`: how long ago it began, or before that, the **Account** was stopped. NULL: it was not | `42501` not the Brain's own work, `through` = `worker` |
| `core_end_unseen(most int) returns int` | *inside*: what stood in the **Group** of an erased person and lies in no other any more is gone: how many, `most` at the most | |

**The word `erase`.** `core_ask_erase` is asked through `browser`, just signed in again; or through `erase`, when the person signed it with their own key, and the API has checked that and noted it with
`core_note_signed`. `core_stop_first` and all that erase are asked through `erase` alone. A stopped **Account** is an ended one: `core_act_as` refuses it by every other way.

How long after they asked a person is erased is a **Setting**: `erase_after_days` in [settings.sql](../nodes/settings.sql).
