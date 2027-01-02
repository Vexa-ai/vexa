# request

What every request carries from its first moment to its last: who acts, how long it may take, and what is said when it is a no.

- **Concern:** what holds for every piece of work of the API, whatever it is about.
- **Without it:** each folder would have its own road to the database, and one of them would forget to say who acts. Some would wait for ever, and some would show a stranger what PostgreSQL says of its tables.
- **With the others:** it asks the database by [postgres](../../../shared/postgres/README.md), and first of all tells it who acts: [nodes of the database](../../sql/nodes/README.md). It leans on no other folder of the API, and
  every other leans on it. [server](../server/README.md) puts in the real database, internet and clock.
- **Tried alone:** yes, without a database and a network, from the folder `brain`: `python3 -m unittest core.api.request.tests.test_open_web`, and so each of [its tests](#its-tests). Each has its own small stand-in for the
  database or the internet. `time_limit`, `remembered` and the lines of `fault` have no test here.

## Anna opens a note

Another folder found out that it is Anna. This is what happens then, and which file does it:

```
1  the clock starts       30 seconds, then it is cut off                                       time_limit
2  who acts               Anna, by a browser, at work in the Group Acme                        forms
3  a way to the database  a free connection, given back at the end                             pool
4  it hears who acts      before anything else is asked. From here on it shows Anna's Nodes    transaction
5  the note is read       or the database says no
6  the no in words        «There is no such thing, or it is not yours to see.»                 refusal
7  one line in the log    which function, the status, the time. No address and no name         fault
```

When Anna writes, steps 4 to 6 are one write: all of it is kept, or nothing.

Nothing here decides who may do what. The database does, and only its answer is put into words here.

## The files

Read these two with care:

- [transaction.py](transaction.py): **the one road to the database**. Nobody gets there without saying who acts, so no code can forget it.
- [open_web.py](open_web.py): **reads an address that a stranger named**, and never one inside our own network. A program that wants to act for Anna names the address of its own page: without this file it could name the one
  where a cloud keeps the keys of our machine, and we would fetch them.

The others are short:

- [refusal.py](refusal.py): **every no there is**, one word for programs and one sentence for a person.
- [time_limit.py](time_limit.py): **how long it may take**, and how long somebody may wait on purpose for news.
- [pool.py](pool.py): **the connections to the database**, shared by all. What runs past its time is cut off, or a few slow questions would keep everybody out.
- [again.py](again.py): **what must be done, and failed the first time**, is tried again until it is done, its time is over or the process ends.
- [fault.py](fault.py): **the lines of the log**.
- [room.py](room.py): **what is large waits until there is room for it in memory**, sent or answered, and hears no after ten seconds. A few at once would else end the process, and with it the work of everybody.
- [remembered.py](remembered.py): **what may be known some seconds late**, so that the database is not asked each time.
- [a_minute.py](a_minute.py): **how many times a minute**, on account of whom.
- [forms.py](forms.py): **what folders of the API hand to each other**: who acts, a request, an answer.
- [outside.py](outside.py): **what is not our code**: the database, the internet, the clock, chance, the settings, the keys. The server puts in the real ones, a test puts in others.

## What always holds

- A write ends whole or leaves nothing.
- Nothing else in the API opens a connection or reads a setting of the machine, but [server](../server/README.md), which puts the real ones in.
- What PostgreSQL itself says reaches nobody: it names tables, and what people wrote. No answer and no line of the log has it, nor a name of a person.
- «Not there» and «not yours to see» are one sentence. Only whoever had a **Right** that ended hears that, and when.
- What may be used only once is never remembered here: two processes would each say yes. The database is asked.

## Doors

This is for whoever writes code that calls these functions.

**The forms** stand in [forms.py](forms.py), field by field.

| Form | What it is |
|---|---|
| `Caller` | who acts. Its fields go to `core_act_as` in this order; the words of `through` stand in [sql/nodes](../../sql/nodes/README.md). It is never changed: whoever needs it otherwise makes a copy, `caller._replace(tool=…)`. `caller.person`: who is behind it, also for an **Automation** that acts for somebody. `caller.judged`: whose **Rights** count, and for such an **Automation** those are its own |
| `NOBODY`, `SIGNING_IN`, `THE_WORKER` | the `Caller` of whoever is not signed in; the one before it is known who somebody is; that of the Brain's own work |
| `ALL`, `WORKER`, `BROKER` | the three ids that every **Brain** has |
| `Request` | how a request came in |
| `Page`, `Sent`, `Open` | an answer that is no JSON; an address to go on to; an answer that stays open |

An id is a text of 36 signs. A time is ISO 8601 with its zone.

How a value goes to the database and comes back stands in [postgres](../../../shared/postgres/README.md).

**The functions**

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `transaction.as_caller` | `caller: Caller` | for a `with`: the open write, `base.execute(sql, values=()) -> list` of rows, read by place or by name. One inside another is a fault: whoever does many things in one write hands `base` on | 503 `busy`; 401 `sign_in`: the **Account** is erased or ended, or `until` is past; what `from_database` makes of an error inside |
| `transaction.on_connection` | `connection, caller` | the same on a connection that is not of the pool: the one that listens to the changes has its own | the same |
| `transaction.must_have_none` | nothing | nothing. For whoever is going to wait for the write of another thread | a write is open on this thread: a fault |
| `pool.Pool` | `make: Callable[[float], Connection]`, `most: int` | `.connection(seconds)`, for a `with`: one that `make` gave, and no more than `most` at one time | 503 `busy`: none came free in time |
| `time_limit.in_the_queue` | `seconds: float \| None, first=False` | nothing. So long all that is done on this thread may wait for a connection, then 503 `busy`, with the seconds after which to ask again; whoever would wait far longer hears it at once. None: as long as it has time. `first`: only until it has one, for then it may have written something | |
| `time_limit.QUEUE_SECONDS`, `time_limit.queue_left` | | the 10 seconds a request has for that; how many of them are left | |
| `pool.keep_connection` | nothing | for a `with`: every `as_caller` inside goes on one connection, one after the other. For work of many small writes that asks nobody outside | 503 `busy`, `postgres.NoConnection` |
| `room.room_for` | `who, sent, file`, `sent` in bytes | for a `with`, while what was sent is read and worked at. Up to 16 KB it never waits | 503 `busy` after ten seconds |
| `room.answers` | `who` | a request of theirs is answered on this thread, until `keeps(0)` | |
| `room.for_answer` | `longest` in bytes | before so much is read for one answer, with no connection to the database in one's hand. Work that answers no request takes no room | 503 `busy` after ten seconds |
| `room.keeps` | `bytes` | the answer stands and takes so much now: the rest of what was taken for it is given back | |
| `refusal.Refusal` | `status: int, why: str, say: str = "", **more` | the no, to be raised. The answer is `{"reason": why, "error": say, **more}` | |
| `refusal.from_database` | `error: postgres.Error` | the `Refusal` for it, by the table below | |
| `refusal.FAULT`, `refusal.BUSY` | | the word and the sentence for a fault of ours, and for too much at once | |
| `refusal.full_since` | | since when this process hears that the disk of the database is full; None, when it heard nothing of it for five minutes | |
| `refusal.REASON` | | the word and the sentence for each code of the database, by the table below | |
| `refusal.no_right` | `base, node: str, status: int, why: str, say: str` | the `Refusal` of a door that says no before the database did, with `right_ended` for whoever had a **Right** | |
| `time_limit.begin` | `seconds: float \| None = None` | nothing. A piece of work begins on this thread; without a number it has 30 seconds | |
| `time_limit.time_left` | | seconds until it is cut off; 0 when it is over | |
| `time_limit.REQUEST_SECONDS` | | the 30 seconds a request has: whoever waited for a service longer than that begins anew, to write down what it answered | |
| `time_limit.WAIT_SECONDS` | | 25: the most a request may ask to wait | |
| `time_limit.may_wait` | `seconds: float` | how long it really may wait: `WAIT_SECONDS` at the most, 0 once the process is stopping. After a wait one calls `begin` anew | |
| `time_limit.leave`, `time_limit.STOPPING` | | from now on nobody waits; whether it was said | |
| `open_web.get_public` | `address: str, most: int, seconds: float, takes = "application/json", turns = 0`. `takes`: which types are asked for; `turns`: how many redirects are followed, each looked at like the first address | `(status, body)`, at most so many bytes, all in this time | 400 `not_public`; 413 `too_big`; 503 `no_answer` |
| `fault.say_fault` | `part: str, error: Exception, request: str \| None` | nothing. A line in the log: the part, the class of the error, its code, the number of the request. Never the text of the error | |
| `fault.say_no` | `part: str, status: int, word: str \| None` | nothing. A line in the log: the part, and the status and the word by which another program or a service said no. Only a short word of letters stands there; any other text is left out | |
| `fault.say_request` | `name: str, status: int, ms: float, request: str` | nothing. The line of a request | |
| `fault.say_numbers` | `what: str, request: str`, and numbers by their names | nothing. A line in the log when a limit said no: the numbers it went by, and never whose they are | |
| `again.do_later` | `work: {part, key, do, until}` | nothing. `do` says True when it is done. It is tried after 1 second, then each time twice as late, 60 at the most, until `until`; then the log says that it was given up. The same `part` and `key` again takes the place of the first. A restart forgets it: what must outlive that is written on its **Node** | 503 `busy`: 20,000 wait already |
| `a_minute.too_often` | `what, who, most`: a kind of count; an **Account**, a place; so many in a minute | nothing. One more try of theirs is counted, in this process only | 429 `too_often`, with `until` |
| `a_minute.is_full`, `a_minute.count` | `what, who, most`; `what, who` | the same in two, for what counts only once it is done: whether they had as many; one more | |
| `a_minute.place_of` | `came_from: str` | from where somebody asks, as it is counted: of IPv6 the first half | |
| `remembered.Memory` | `seconds: float, most: int = 20000` | `get(key)`, `keep(key, value)`, `forget(key)`, in this process only | |
| `outside.use`, `outside.outside`, `outside.Outside` | `use`: an `Outside` | what was put in | `outside()` before `use` is a fault |
| `outside.this_moment` | | the time by that clock, a `datetime` with its zone | |

**What an error of the database becomes.** What our own codes mean stands in [sql](../../sql/README.md).

| Code | Refusal |
|---|---|
| 42501, 23503 | 404 `not_found` |
| VX004, 25006 | 403 `not_allowed` |
| VX007 | 401 `sign_in` |
| class 22 | 400 `invalid` |
| 23514 | 409 `refused`; for the version of a **Node** `changed`, with `rev` as it is now |
| 23505 | 409 `taken` |
| VX006 | 409 `which_group`, with `groups` |
| VX001 | 429 `limit`, with `what` and `until` |
| 54000 | 413 `too_big` |
| 40001, 40P01, 55P03, 55006, 57014, 25P03, class 53 | 503 `busy` |
| 57P01 to 57P03, class 08, no connection | 503 `away`: the database is not there |
| 53100 | 503 `full`: its disk is; reading goes on |
| anything else | 500 `fault`; the log has the rest |

One of our own functions may say more exactly why: when the name of the constraint, or the detail, is a word of `refusal.WORDS`, this word and its status count. A detail in JSON goes into the answer; about an install
it stands there under `answer`. Our own sentence reaches the caller, but for a 404.

**The words** stand once, in `refusal.WORDS`, each under its status; what a status means stands in [api](../README.md). Asking again as it is helps after 503, and after 409 `changed` when one has read
again. The addresses of OAuth answer in the words of OAuth, which are not in this list.

## Its tests

- [test_as_caller.py](tests/test_as_caller.py): it is said first who acts, and a write that failed leaves nothing.
- [test_refusal.py](tests/test_refusal.py): what a no tells, and what it never tells.
- [test_open_web.py](tests/test_open_web.py): an address a stranger named never leads into our own network.
- [test_again.py](tests/test_again.py): what was promised is tried until it is done, or the log says that it was not.
- [test_pool.py](tests/test_pool.py): no connection is lost, and whoever asked first gets the next one.
- [test_room.py](tests/test_room.py): a few large ones at once find no room and hear it in words, and what an answer took is given back once it is out.
- [test_contract_database.py](tests/test_contract_database.py): the examples of [database](../../../shared/contracts/database/README.md), from the side that asks.
