# runs

What is done without a person: **Automations**. A meeting ends, and its summary should be there in the morning though nobody was looking.

- **Concern:** an **Automation** runs with nobody there.
- **Without it:** nothing would happen in the **Brain** unless somebody pressed a button. What is over would stay, and an erase whose day has come would not be done.
- **With the others:** the queue, the places and the end of what is over are kept by the database: [work](../../sql/work/README.md). [changes](../changes/README.md) says that something is new and which process leads,
  [language](../language/README.md) what the text of an **Automation** means, [nodes](../nodes/README.md) reads, and [connections](../connections/README.md) knows the **Grants**. The **Steps** themselves are done in
  [steps](../steps/README.md). Once a minute it also has [erase](../erase/README.md) and connections go on with what they began. Only [server](../server/README.md) asks it: to start, to stop, and for what a **Keeper** sees.
- **Tried alone:** in part, without a database. The database is the stand-in of its [contract](../../../shared/contracts/database/README.md), which answers what each test says ([stand_in.py](tests/stand_in.py)); the doors of `steps`,
  `nodes` and `connections` are put aside one by one. `upkeep.py`, `load.py` and the choice in `many_nodes.py` have no test here.

## A meeting of Anna ends

A **Package** has an **Automation**: when a meeting ends, write down what was agreed in it.

```
1  the meeting is marked as ended             the change is noticed                            changed.py
2  does it begin this Automation?             the right Kind, the right Collection             started_by.py
3  a run waits in the queue                   once, however often the change is read           queue.py
4  a Worker takes it, for a limited time      and asks all of it again: is the Automation
                                              still switched on, does Anna's yes still live?   claim.py
5  the service is asked what was said         that is the first Step. It is noted as done      run.py
6  the Worker dies                            another takes the run three minutes later         queue.py
7  what was agreed is written down            the second Step: the first is not done again      run.py
8  it is over: done, refused or failed        its Keeper sees which, and can say «again»       outcome.py, seen.py
```

Other things begin in the same way: an hour comes, such as four in the morning, or a service calls by itself.

A run acts in the name of the **Account** of its **Automation**, and can do no more than that one may.

## The files

Read these three with care:

- [claim.py](claim.py): **may this run begin, and for whom**. It is asked again, for much can change while it waits: somebody switched it off, or took back their yes.
- [run.py](run.py): **one run**, its **Steps** one after the other, and what is kept between them.
- [loops.py](loops.py): **no ring**. One **Automation** changes what wakes another, and that one what wakes the first: after so many turns it is stopped.

What begins:

- [changed.py](changed.py): **something changed**. All changes are read once, in their order.
- [started_by.py](started_by.py): **which Automations a change begins**.
- [schedule.py](schedule.py): **the clock**.
- [many_nodes.py](many_nodes.py): **one Automation, many Nodes**: whose turn it is when the clock goes through them.
- [load.py](load.py): **which Automations are in force**, which cannot work, and why; and in whose name each acts.

What goes on:

- [worker.py](worker.py): **the Worker**. It begins and ends with the API. One process of many does the work, the others stand by.
- [threads.py](threads.py): **how many runs go at one time**.
- [queue.py](queue.py): **what waits, and who has it now**. On account of one **Account**, **Node** or **Group** only so many begin in a minute.
- [outcome.py](outcome.py): **how a run ended**, and whether it is tried again.
- [places.py](places.py): **how far something was read**, so that it goes on from there.
- [upkeep.py](upkeep.py): **what time brings**, each minute: what is over goes, an erase whose day has come is done, an end at a service goes on.

What people see:

- [seen.py](seen.py): **what its Keeper can see and do**: the last runs, all that stopped, «again», on and off.
- [tell.py](tell.py): **something of the Worker itself went wrong**, and the **Keepers** of «all» must hear of it.

The tests try what would do a thing twice, lose a run, or let one go on in the name of somebody who said no:

- [test_what_begins.py](tests/test_what_begins.py): it begins for the right person alone, an event is only what the **Broker** brought, and no change is lost.
- [test_clock.py](tests/test_clock.py): a share of many **Nodes** that was broken off is queued to its end, and each look has its own time.
- [test_one_run.py](tests/test_one_run.py): a run goes on after its last **Step**, writes nothing once it is lost, and does not go in a ring.

## What always holds

- **No code of a Package runs here**, only **Steps** that the **Brain** knows.
- **Once.** The same change, the same hour and the same event make one run. A **Step** that is done again is known by its number, and writes nothing twice.
- **In order.** The runs about one **Node** go one at a time.
- **A run works in one Group.** Which one, says [sql/work](../../sql/work/README.md); what it may there, the database.
- **A write begins something only where its run may recall the Node.** That a **Node** was made, changed or ended is its history. By a **Grant** the run reads it in the **Group** that person has for themselves; without one in the
  **Group** where the **Node** stands, and only when everybody there may recall it. Each way of beginning is tried whole in [core/tests/whole/what_begins.py](../../tests/whole/what_begins.py).
- **One holds it.** A **Worker** that lost a run, because its time was over, can write nothing in it any more.
- **What cannot be told now holds up nobody else.** It becomes a run that did not begin, with the reason. Only for a busy database one waits.
- **A no of a Right is final.** Such a run does not begin again by itself: its **Keeper** says «again».
- **One Group does not stop the others.** When too many of its runs wait, what more it calls for is read later, from a place of its own. For an **Automation** of «all» the same holds for each person. The clock is not counted
  so: one start of it has 200 **Nodes** at the most.
- **Switched off is off.** While `worker_on` says no, no **Automation** runs, and what waits goes on waiting. Upkeep goes always.
- **What is kept of a run** is no text of a **Node** and no words of a person, but for the answers that a later **Step** still needs. How long, says [sql/work](../../sql/work/README.md).
- **Five things are told to everybody who keeps the Brain**, as the **Fact** `trouble` on «all», once a day at the most: `changes_lost`, the **Worker** stood still for so long that some **Automations** did not begin;
  `erase_failed`, an erase could not begin in ten tries, is not done after a day, or a key at a service could not be seen to be gone; and `key_open`, a person is erased and these services have not said yet that theirs is ended; and `disk_low`, less than 15 % of the disk of the database is free; and `erase_waits`, the day of so many has come, and a **Group** of theirs, in which others work, has no other **Keeper** yet. No person is named. That one **Automation** failed only its **Keeper** hears, under what waits for them.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed. `caller` is `Caller` of [request](../request/README.md), and so are the words of a refusal.

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `worker.start()` | nothing | None. The loops go on their own threads: changes, the clock, the queue, upkeep | never. Without a database the loops wait for it |
| `worker.stop(seconds: float)` | how long it may take | None. The runs that were going are given back to the queue, and each goes on after the last **Step** that was done | never. What it could not give back in time is taken again when its time runs out |
| `seen.stopped(caller)` | at most 100 of each | `{waiting, off, trouble}`: what stands still in the **Groups** they keep, what such a **Group** switched off, what the **Worker** told of, and `disk_full` while this process hears it of the database | |
| `seen.runs_of(caller, automation: uuid text, most: int = 20)` | at most 100 | a list of runs, the newest first, in the form below | 404 `not_found`: no such **Automation**, or not for the caller to see, or the caller keeps no **Group** it works for |
| `seen.again(caller, run: uuid text, aside: bool = False)` | `aside`: put it aside, do not run it | `{"run": uuid text, "state": "waiting" or "aside"}`. It goes on after the last **Step** that was done | 404 as above. 409 `refused`: it did not fail, or was put aside or begun again already |
| `seen.switch(caller, automation: uuid text, on: bool, group: uuid text)` | `group`: for which **Group** | `{"automation": uuid text, "group": uuid text, "on": bool}`. The same again changes nothing | 404: no such **Automation** or **Group**, or not for the caller to see. 403 `not_allowed`: the caller does not keep that **Group** |

Each of the three of `seen` also refuses with 400 `invalid`, 401 `sign_in` and 503 `busy`.

A run, as `runs_of` gives it:

| Key | Form | What it is |
|---|---|---|
| `run` | uuid text | which one |
| `state` | `"waiting"`, `"going"`, `"done"`, `"nothing to do"`, `"refused"`, `"failed"` or `"aside"` | how it stands |
| `why` | text or None | one word: of the list of refusals, or of the words below. Of one that did the rest while some of many were refused, `done` too: how many and why, such as `3 refused: 2 not allowed, 1 too big`. Never a text of a person |
| `step` | int or None | the **Step** it ended at |
| `queued`, `began`, `ended` | time text or None | when |
| `wrote` | int | how much it changed |

Words only a run has:

| Word | What happened |
|---|---|
| `not_so` | what it asks for is not so, or there was no **Node** for it |
| `not_in_force` | its **Automation** is no more, was changed since, or is switched off |
| `over_settings` | it asks for more than the **Settings** allow |
| `grant_ended` | the person it is for lets it no longer |
| `nobody_there` | the **Account** it acts as has ended |
| `sees_nothing` | its **Account** has no **Right** in the **Collection** where it works, so nothing there begins it: a **Keeper** gives it one |
| `connection_unseen` | the person it would begin for does not see the **Connection** it goes by |
| `groups_apart` | the **Node** stands in one **Group** and the **Automation** lies in another, and neither is inside the other: so there is no **Group** it may work in |
| `ring` | it went in a ring |
| `too_many_tries` | somebody was busy each time |
| `erased` | it was about something of an **Account** that was erased, and is put aside |

### One run, and who holds it

A **Worker** holds a run for a limited time. Each word about the run is said with the lease it was taken by, so a **Worker** that lost it changes nothing.

| Here | In the database (`sql/work`) | When |
|---|---|---|
| `queue.begin_run(automation, cause, order_key, start, starter, why=None)` | `core_queue_run` | the same, for what a change or the clock begins: refused as `too_often` once so many began in this minute |
| `queue.queue_run(automation, cause, order_key=None, start=None, result=None)` | `core_queue_run` | something calls for a run. The same change, slot or event queues it once |
| `queue.take_run(longest)` | `core_claim_run` | a thread is free |
| `queue.hold_on(runs)` | `core_hold_runs` | every fifteen seconds, for all that go in this process |
| `queue.still_mine(run)`: gives `(base) -> bool` | `core_still_mine` | first inside each write, and inside the one that keeps the place in a service |
| `run.reached(run, number, kept)` | `core_reached` | a **Step** is done. `kept` is what cannot be read anew: the ids of what was made, the time the run goes by, for whom it goes on since a **Step** `act_for`, and by which **Grant** (it is asked anew whether that lives), how much it wrote, how many things were refused and why, the marks of its chain, and of the answers only those that a later **Step** reads. No text of a **Node** or a **Fact**. Too big ends the run `failed`, `too_big` |
| `outcome.finish(run, state, why=None, step=None, wrote=0)` | `core_finish_run` | it ended |
| `outcome.try_later(run, until)` | `core_try_later` | the process stops in the midst of a **Step**: at once; 429 waits till `until`; 503 waits longer each time, and the last of `run_tries` ends it, or of `request_retries` when a service does not answer. 409 `changed` is read again at once, twice. Any other refusal ends the run `refused`, a fault of our own `failed` |
| `queue.give_back(run)` | `core_give_back` | the process stops between two **Steps**; or before the first **Step** the database was busy, or all **Automations** were switched off. It counts as no try |

A busy database is told each of these words again, as long as the run is ours. A process that is killed gives nothing back: another takes its runs when
their lease ends, three minutes after the last sign of life. One that lives but could not say so for as long has lost them too: it writes and asks nothing more.

If the **Worker** dies after a **Step** wrote and before `reached`, the **Step** is done again under the same `work`, and the write is known by its number: an
`edit` that says what must hold before it asks for that first, for after its own write it does not hold.

`now` is one time for the whole run, also when it is tried again: when a **Worker** first had it. So the same question goes out under the same number, for a
service hears another one under it as a mistake, and refuses it for good. Only `when`, as long as no **Step** is done, is judged by the time it is.

A **Setting** of a **Package** that an **Automation** reads holds as it stands for whom the **Node** of the run is of: the person, or the **Group**. The limits are those of the **Group** the **Automation** is of.

A run that was put back asks all of `claim.py` anew too. The person it is for is never taken from the queue: it is whose own the **Node** is, or whose own **Collection** it lies in.

The **Settings** this folder reads, what each means and its usual value: [settings.sql](../../sql/nodes/settings.sql), the one list of them.
