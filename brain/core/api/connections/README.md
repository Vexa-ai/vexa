# connections

What a person has at other services, such as their calendar: connecting it, asking it, hearing from it, ending it.

- **Concern:** the **Brain** reaches another service only as a person allowed it.
- **Without it:** no **Automation**, **Agent** or page could know of a meeting in Anna's calendar, and no model could be asked; or each of them would hold Anna's keys.
- **With the others:** it asks the **Broker** for every service and every model, in the words of [their contract](../../../shared/contracts/broker/README.md). Which **Grants** live it asks
  [the database](../../sql/access/README.md); a **Connection** and a **Grant** it reads and writes as any **Node**, by [nodes](../nodes/README.md). The page a person presses on is made with [signin](../signin/README.md), what is
  sealed or signed with [keys](../keys/README.md), and waiting is done by [changes](../changes/README.md). Everything above it that needs a service asks it, by the [Doors](#doors).
- **Tried alone:** `python3 -m unittest core/api/connections/tests/test_*.py`, from the folder `brain`, with no database and no service. A small **Brain** in memory, on the stand-in of the [contract](../../../shared/contracts/database/README.md) of
  the database, and a **Broker** that answers what a test tells it stand in for both: [stand_in.py](tests/stand_in.py).

## Anna connects a calendar

An **Automation** could prepare Anna for tomorrow's meetings, if it could read Anna's calendar. But whoever holds the key to a calendar can do anything with it.
So no key is ever here. All keys are at the [Broker](../../../../broker/README.md), a program of its own, and this folder asks it, in Anna's name.

```
1  Anna sees what will be read, and until when      «your meetings, for a year»                       connect.py
2  Anna presses Connect                             the yes counts for exactly what was shown         prove.py
3  Anna lets this Automation act there              this is the Grant, a Node that Anna can end       grant.py
4  the calendar's own page asks Anna                then Anna is back here, and the Broker has a key  connect.py
5  the Automation asks for tomorrow's meetings      does the Grant live? Yes, so the Broker asks      ask.py, broker.py
6  a meeting is moved, and the calendar says so     it is written down, and the Automation wakes      events.py
7  Anna presses Disconnect                          the Grant ends at once                            disconnect.py
8  is the key gone too?                             the Broker is asked until it says so              ending.py
```

Some services have no page that asks. For those Anna brings a key of their own: it is typed into our page once, goes on to the **Broker**, which tries it, and is kept nowhere here.
Some take either: whoever does not sign in there may give a key they made there. The page says what such a key may do beyond what is asked here, and an administrator's is refused.

## Boris reads a meeting that Anna recorded

What was said in a meeting stays at the service that recorded it. Here lies only a **Node** that says which meeting it is. Anna shares that **Node** with Boris, and Boris opens it.
Boris has no key, so it is read with Anna's, and only this one meeting: what is asked for stands in the **Node**, and never comes from Boris.
While the meeting goes on its words come to Boris by themselves. The live stream of the service is that of the room, where Anna may hold another meeting afterwards. So it only says that there is more, and what Boris gets is read anew for this one meeting.
When Anna takes the **Node** back while the meeting goes on, Boris hears nothing more after a quarter of a minute; so it is with a recording that is being heard. The recording itself plays for whoever keeps the **Group** the **Node** stands in, and for whoever is shown it on a **Site** of Anna's.

## The files

Read these three with care:

- [behind_node.py](behind_node.py): **may this one have the words behind a Node**. One no, or one question nobody can answer, and nothing is given.
- [grant.py](grant.py): **a person let an Automation act for them**: how it begins, whether it lives, how it ends.
- [connect.py](connect.py): **the page that says what will be read, the way to the service and back**. It must end with the same person in the same browser, or somebody could get the key of another.

Connecting and ending:

- [prove.py](prove.py): **the person said yes**. Their own key or app is tried first, and counts only when it works.
- [broker_right.py](broker_right.py): **may the Broker read a Connection of one's own**, and with which **Group** its owner shares it. It keeps a key only as long as it may. What is saved on the page changes only the **Group** that stands chosen there; any other it is shared with is named there and stays.
- [why_not.py](why_not.py): **why it was not connected**: a sentence for the person, the word of the service for the log, and the page they come to then.
- [disconnect.py](disconnect.py): **ending one, or all** when a person is erased.
- [ending.py](ending.py): **an end the Broker has not said yes to**. It is kept, so that a restart forgets none, and asked again each minute.

Asking and hearing:

- [ask.py](ask.py): **one question to a service**, with one's own Connection or through the owner of a **Node**.
- [broker.py](broker.py): **how the Broker is spoken to**: for a call, and for what is a person's own.
- [model.py](model.py): **how a model is asked**, and what one's own key to one may be used for, and for how much money.
- [broker_stream.py](broker_stream.py): **words as they are spoken, and recordings**: who gets them, and how much at once.
- [live.py](live.py): **one stream and one reading for all who follow the same**: ten people at one meeting are one question to the service.
- [events.py](events.py): **what a service sends by itself**, written down once.

And what the others ask:

- [described.py](described.py): **what a Connection is**, what a **Package** says of it, and which **Nodes** its **Automation** alone wrote.
- [list.py](list.py): **what a person has connected**, how each stands, and when it last gave an answer, so that one sees which has stopped.

## What always holds

- **Nobody but the Broker sees a key again.** It is not kept here, not logged, and stands in no refusal.
- **What is not plainly allowed is «not there».** Not there, somebody else's, and not given to this program sound the same.
- **Whether a Grant lives is asked each time.** When it ends, the next question is refused. So it is while its person may not see the **Connection**, as when they left the **Group** it stands in.
- **A Grant that ran out takes nothing along.** Anna's coming meetings stay as they were last known, until Anna connects again or presses Disconnect. Either ends that **Grant** too.
- **What is shown is what is agreed to.** When anything changed meanwhile, it is shown again.
- **A key is given once.** Who may use it, for what and for how much is changed without it. To sign in again is asked for a new key, another **Group**, one more use or a higher limit, and not to go on or to allow less. It is asked before the key is typed: whoever has none there yet signs in again first, and the page then opens by itself.
- **It is connected only when it works.** When a new key fails, nothing of it stays, and what was connected before stays as it was.
- **One comes back to where one was.** Whoever began on another page of ours returns to it once it is connected, and somebody new goes on to the page they signed in for. Whoever does not connect has a link that leads on. An address of anybody else is passed over, and nobody can change it on the way.
- **Who was refused is told why.** They said no there, a box was left unticked, it was another account, or no answer came. What the service itself wrote is not shown.
- **What happens twice does no harm twice.** A press, an answer from a service and an event count once. A question with the same number goes out once.
- **Whoever ends the Node of their own Connection has disconnected it.** The **Broker** hears that it is not there and drops the key, as a rule within two minutes. Whoever brings it back finds it `off`, and connects it anew.
- **An end is not lost while the Broker is silent.** What nobody can confirm is said so, and not called done.
- **A slow service holds up nobody else.** Whoever waits for new words is woken when they are there.
- **Words that come from a service are data**, never an order to whoever reads them.

## Who may use a Connection

| Who | What is asked, each time anew |
|---|---|
| a person, or their key made on the machine | the act `use` of [rules.sql](../../sql/access/rules.sql): with the key of a **Connection** goes out whoever may change in a **Group** it is in |
| a program | the same, by what its person let it change |
| a job | the same, in the one **Group** it works in |
| an **Automation** | the **Grant** names it; or it asks for nobody, where a service needs no key |

Where each signs in for themselves, such as at their mail, one also has to see the **Grant**: it stands in the own **Group** of its person. So a job for Sales reads none of Anna's mail, though Anna connected it, and neither does a program that was let only into Sales.

What a service holds for a **Node** reads whoever sees the **Node**, with the key of its owner: a person, a program or a job. A job reads so what stands in its one **Group**. A recording hears whoever keeps the **Group** its **Node** stands in,
and a guest of a **Site** that shows it. All three the database says: `see` and `hear` of `core_may`.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

`caller` is `Caller` of [request](../request/README.md); a door without `account` is about the caller's own things. `connection` is the id of a **Node** of the Kind `Connection`. A time is a text such as `2030-01-31T09:00:00Z`.
Every door may refuse 401 `sign_in`, 503 `busy`, and 503 `no_answer`: the **Broker** is silent, or none is set up. The other words:

| Status | Words |
|---|---|
| 400 | `invalid`: not the form written here |
| 403 | `not_allowed`: a person's own hand is needed, or the service does not let this person do that; `sign_in_again`; `start_again`: another browser, used, or late |
| 404 | `not_found`: not there, or not for this one |
| 409 | `connect_first`: no living **Grant**, or the service takes the person's key no more; `changed` since it was shown; `already_done`: pressed before; `refused` for good, by the service or the **Broker**; `personal`: it cannot be shared |
| 413, 429 | `too_big`: ask for less, or read it at the service; `limit`: close one first; `too_often` |

### Connecting and ending

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `list.connections` | `caller, agreed=False` | a line for each: `{id, name, title, opens, state, until, used_by, last_worked, why}`. `opens`: `sign_in`, `key`, `app`. `state`: `off`, `waiting`, `on`, `ending`. `used_by`: ids of the **Automation**, or of **Groups**. `last_worked`: right to the hour. `why`, when it is `off` and not by the person's own hand: `expired`, its time is past; `ended_there`, the service ended the sign-in. With `agreed`, as `/api/connections` asks, a key to a model that is `on` has `agreed` too: `{what_for, how_much, consent, stands_still, models}`. `consent` is the number that a job names, and another one once the yes to `chat_tools` was taken back and given again; null until `chat_tools` is among `what_for`. It comes also while the **Broker** is silent: such a key has then `unread: true` and no `agreed` | |
| `connect.start` | `caller, connection` | what will be read; nothing is written: `{title, host, gets, until, opens, events, days, own, sum}`. `sum` binds the yes to exactly this. `own`: what the **Broker** says of one's own Connection | 403, 404, 409 |
| `connect.page` | `host, login, caller, connection, back=None, why=None`. `back`: a page of ours, such as `/?p=start`; any other address is passed over. `why`: a word of `why_not.SAYS`, when it was tried just now and did not work; the page says it in a sentence | the same as the page `/connect/{id}?back=…`. Its form is for the door `connect` of [signin](../signin/README.md), with `{connection, sum, back}` | as `start`; `sign_in_again`, where it takes only a key or an app and has none yet |
| `connect.sign_in_again` | | the refusal `sign_in_again` | never |
| `why_not.page_of` | `connection, back, **more` | `/connect/{id}` with `back`, and with `why` or `again`. With `again` whoever opens it signs in again first | never |
| `why_not.page_after` | `connection, back, why=None` | where the person goes on to: `back` once it is connected; else `/connect/{id}`, which says why not and where they can try again, and `back` goes along | never |
| `prove.proof_in` | `request` | what was typed into that page, as `proof` below | 400 |
| `prove.prove` | `caller, pressed, proof`. `pressed`: `Pressed` of signin. `proof`: `{}`; or `{where}`, the address at which they sign in, for a service where each company has its own; or `{key, group, use, for_all}`, where `use` is `{what_for, how_much}` or None, and with `for_all` this key pays for everybody who has none: only a **Keeper** of the **Brain** says so, and it is then the **Setting** `paying_key`; or `{client_id, client_secret, group}` | `{"state": "on"}`; or `{"state": "waiting", go_to, keep}`: the page of the service, and what the cookie of this browser keeps | 400, 403, 404, 409 |
| `connect.came_back` | `caller, answer`: `{state, code, error, keep}` | `{connection, state, next}`; here `state` is `on` or `refused`, and `next` is what `page_after` says. Is the **Broker** silent, it is `refused` too: the answer of the service is used up, and one press begins anew. None: this is an answer to a sign-in and not ours | 403 `start_again` |
| `connect.first_one` | `caller`, somebody new; `back`: the page they signed in for, and go on to | `{connection, go_to, keep}`, or None. A sign-in never fails by it | never |
| `disconnect.disconnect` | `caller, connection` | `{"state"}`: `ended`; `ending`; `not_confirmed`: over, but nobody could say that the key is gone. Asked again it goes on with what is left | 403, 404 |
| `disconnect.all_connected` | `caller`: as below | a line for each of what they have at services, for `close_all`. Asked before their **Account** is shut: a shut one sees no **Connection** | never |
| `disconnect.close_all` | `caller`: the person, or `erase` for them; `lines`: of `all_connected`. At the next try they are known | one of these three words, for all they have at services and every address where the **Broker** took events for them | 403 |
| `ending.leave_to_the_brain` | `account` | nothing. They are erased though the **Broker** has not confirmed all: the **Worker** goes on asking for it alone | never |
| `disconnect.go_on_ending` | | of the people who are erased: the names of what is still open. The **Worker** asks it once a minute | never |
| `grant.grant_of` | `caller, account, connection` | `{id, connection, account, automation, calls, until, state}`; here `state` is `waiting` or `active`. None when none lives, and for an **Automation** that it does not name. For the person, an **Automation** and the **Worker** | 404 |
| `grant.next_living` | `caller`, the **Worker**; `automation`; `after`: a **Grant** | `id` and `account` of the next living **Grant** by which this **Automation** acts for somebody there, or None | |
| `described.by_name` | `caller, name` | the Connection a **Package** brought under this name | 404 |
| `broker.now` | | the time now, as the **Broker** is told it | |

The **Broker** drops the key of a **Grant** within a minute after its end, and tells nobody. So `key_gone_minutes` after the end it is `not_confirmed`.

### Asking and hearing

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `ask.ask` | `caller, connection, name, inputs, number=None`. `name`: a call the Connection declares. `inputs`: at most 32 plain values, or lists of 64. `number`: a uuid, the same for the same question; `NUMBERS` is what others work theirs out from | what the service answered | 400, 404, 409, 413, 429 |
| `ask.ask_about` | `caller, node, name, inputs`. `inputs`: only `pick`, `fields`, `after`, `limit`: which part of a list is wanted, and of each line which fields. `pick` is a path such as `/segments`; in a list a number is the place, `/recordings/0/files` | what stands behind this **Node**; with `pick`, `{items, after, total, next}`. Of a call with `wakes` it is read once for all who ask or follow, so it may be `words_read_every_seconds` old, and older while very much is read | the same. What is not plainly allowed is 404 |
| `ask.play_about` | `caller, node, name, start=None, file=None, pick=None` | the same as it comes. With `pick`, a path such as `/segments`: the lines of what goes on now, for a browser that may read this **Node**. Each piece is `{lines, gone}`: what is new or was said anew, and the ids of what was taken back. Only for a call with `wakes`. Else a recording, like `stream_from`. `file`: which one | the same |
| `broker_stream.stream_from` | `caller, connection, ask`: `{name, inputs, node, start}`. `start`: the last mark one has, or the first byte. For a guest of a **Site** recordings alone | None once at the start, then `{mark, line}` as they come, and None after 15 quiet seconds. Of a file `{status, type, length, range}`, then bytes. A minute without a line ends it, and the browser comes again with its last mark | before the first piece: 400, 403, 404, 409, 429 `limit`. After it, it only ends |
| `broker_stream.read_new` | `caller, node, name, inputs, after=0, wait=0`. `inputs`: `{pick}`. `after`: how many finished lines one has, or its digits. `wait`: at most 25 seconds | `Waits` of [changes](../changes/README.md), whose answer is `{items, after, next, total}`, at most 200 lines. `next` is the following `after`. With `wait` 0 the answer itself, read once | 400, 404, 409, 429 `limit` |
| `events.came` | `event`, as the **Broker** brought it: `{node, source, body: {kind: "hook", connection, event_id, body}}` | `{id}` of the **Fact** | 400, 403, 404; 409 `taken`, with «already exists» in `say`: by these words the **Broker** knows that it is written |
| `model.ask_model` | `caller, key, messages, tools, number, tell=None, choose=False`. `choose`: the model only chooses among given answers, and the Setting `decisions_think` says how much it thinks for that. `key`: the `Token` of a job, in which stand the job, the Connection, the model and the use. What the model costs and how long it may answer says the **Setting** `models`. `number`: 32 signs, one for each question. `tell(text)`: hears the text as it grows | `{content, usage, stop_reason}`. What it cost is added up with the job | 400, 403, 413, 429; 409 with the word of the **Broker**, such as `duplicate_request`, or `budget_exceeded` with `needs: {limit: "unit" or "month", cents}`, to what that limit is to be raised for this question, and `bad_model` for one that is no longer in `models`; 503 `provider_refused`, `bad_model_response` |
| `model.spent` | `connection` | how the key stands that pays for everybody who has none: `{provider, today, month, full_until}`, in millionths of a dollar. `{}`: this one does not, as the **Broker** says with 404 or 409. None: the **Broker** is silent, or did not take the question | never |
| `model.may_search` | `account, connection` | whether this person let their key look on the internet. False while the **Broker** is silent | never |
| `described.may_use` | `caller, id` of a **Connection** | whether they may go out with its key: the act `use`, which the database alone answers | never |
| `described.may` | `caller, act, node`. `act`: a word of [rules.sql](../../sql/access/rules.sql) | yes or no, as the database says it | never |
| `described.eyes_of` | `account` | a `Caller` that sees what this person sees and writes nothing | never |

A run gives its own number for each **Step**, so a **Step** done again asks the service nothing twice. An event `connect:<id>` is written only while the **Grant** of that id lives.
Any other does not say whose it is: the **Automation** that takes it finds the person.

What the **Broker** lets a model be asked, by the use in the key of the job:

| Use | What may be asked | How often in one job |
|---|---|---|
| `notes` | 1 to 64 texts, the last one not the model's own, no **Tool**. For a job that lasts, such as one that follows a meeting | as often as the limits allow |
| `chat` | one text of at most 4,000 signs; with `brain_mcp` 5,000, then a **Tool** and its answer each turn | one talk |
| `task` | the same with `public_web_search`. The search is a question of its own, with this one **Tool** | one talk, and one search |

A question is at most 64 KiB. How many a minute and at once, the **Settings** `own_calls_…` say. A job that is asked for again has its turns and its money anew. One that is only taken again, because its agent
fell silent, has not: its talk is refused as `duplicate_request`. Where the key of the **Brain** pays, each question counts by its own number, so such a job begins its talk anew. What is spent for the day then says
409 `full_today`, and a key that no longer pays 409 `no_payer`: the job is put down and waits.

### Settings

The **Settings** this folder reads, what each means and its usual value: [settings.sql](../../sql/nodes/settings.sql), the one list of them. What only the **Broker** holds to it asks for every few seconds (`BROKER_ASKS` in [settings.py](../nodes/settings.py)).

A new model, or a new price, is a new value of `models`, set by a **Keeper** of the **Brain** over `POST /v1/setting`: no line of code changes. It holds within five seconds. A model with no price is no value of it, because by
the price a job is held to its limit of money. A model that must be asked in another form than these, such as one that does not think, needs a change in `calls/model.py` of the **Broker**.

### What a Package says of a Connection

A declaration `account.grant:<name>`, usually that of the **Connection** and of the same form, or `account.first_grant` for the one that everybody new is asked for. When it is malformed there is no **Grant**, and never a wider one. The form of the **Node** itself is in
[shared/contracts/broker](../../../shared/contracts/broker/README.md).

| Field | What it says |
|---|---|
| `connection`, `automation`, `days`, `calls` | the name of the Connection, the **Account** that may act, for how many days, by which 1 to 32 calls; no longer than the **Setting** `grant_days` says |
| `gets` | the same in words, for the page: `["your meetings"]` |
| `service` | `<service>_user` is the field with the number of a person there |
| `kind`, `reader_calls` | the Kind of the **Nodes** others may read behind, and for each call which field gives which input. Such a **Node** counts only while `automation` alone ever wrote in it, for whoever writes in it could name another meeting |
| `bytes_calls` | `{call: {bind, value}}`: a recording. `value` is the input that says which one |
| `tied_by` | the kind of link from such a **Node** to the one that people and jobs know |
| `wakes` | `{call: {by, bind, line, finished}}`: which stream says that there is more, which field is the id of a line, and which says that it is finished |

## Its tests

- [test_contract_broker.py](tests/test_contract_broker.py): what we say to the **Broker** has the form of the contract, and what it says is taken as the contract has it.
- [test_connecting.py](tests/test_connecting.py): what does not work leaves nothing behind, one press counts once, and who comes back is who left.
- [test_grant.py](tests/test_grant.py): an **Automation** acts for a person only by what they gave, and for no longer.
- [test_behind_node.py](tests/test_behind_node.py): everything but a plain yes gives no words behind a **Node**.
- [test_stream.py](tests/test_stream.py): whoever waits for new words misses none, and nobody holds a place they left.
- [test_ending.py](tests/test_ending.py): what a person ends is ended here at once, and is tried at the **Broker** until it says so.
- [test_events.py](tests/test_events.py): an event is written once, for the person whose it is.
- [test_broker_right.py](tests/test_broker_right.py): one's own key is offered only to people one works with, and a share the page did not show as chosen stays.
