# stand

What everything is tried on: the same made-up people in every test, and something that stands in for each part that is not there.

- **Concern:** what a test has in the place of what is not there.
- **Without it:** no part could be tried without all the others, and every test would invent people of its own.
- **With the others:** it leans on [contracts](../contracts/README.md) and [postgres](../postgres/README.md) and on nothing else, but for the real database, which loads `core/sql`. The tests of every part use it.
- **Tried alone:** each stand-in answers the examples of its contract in a test of its own, with nothing else there. The real database needs a PostgreSQL.

## The people

```
all                    kept by Dana
 └── Acme              kept by Anna and Carl; Acme Sales may see in it
      └── Acme Sales   kept by Boris; Fay may change in it
Eve                    is in no Group but «all» and the one they have for themselves
```

Acme and Acme Sales are closed: a **Right** in the **Group** around them does not count inside.

Every test of what must stay hidden asks as Eve. Anna let in a program that may only see, and Carl one that may change something, and so take jobs. Plan is a **Node** that stands in the **Group** Anna has for themselves, so only Anna sees it. Handbook stands in Acme.

## A story

Most rules of the database are tried by a story, a text with one case a line, read from top to bottom:

```
who    | what they do              | what must come out
Boris  | opens Plan                | not there
Anna   | lets Boris see Plan       | yes
Boris  | opens Plan                | opened
```

It is played on a real and empty PostgreSQL. A new case is one more line. `no` asks for a refusal, `no: <words>` for one with those words, and an error that is no refusal never passes for a no.

## A part tried alone

An **Agent** needs a **Brain** and a model to work. In a test it gets a stand-in for both: the model says what the test told it to, and the clock goes on when the test moves it. So half an hour of silence
is tried in no time, and nothing is paid.

## The files

- [people.py](people.py), [nodes.py](nodes.py): **who is there**, and what they wrote. Read these first.
- [database/](database/README.md): **the database**, three ways: a real one that is new and empty, a story played on it, and a stand-in.
- [brain/](brain/README.md): **a Brain** in memory, for an **Agent** and the installer.
- [agent.py](agent.py): **an Agent** that does any job by its contract and knows nothing else.
- [model.py](model.py): **a model** that says what it was told to.
- [service.py](service.py): **an outside service**, and a **Broker**.
- [clock.py](clock.py): **a clock** that a test moves.

## What always holds

- A stand-in is handed to a part from outside, in the place of the real thing, and has its form. What neither its contract nor the test says, it does not answer: it stops the test and says what was asked.
- It is made from the forms and examples of its contract, never from the code it stands in for, and one test runs the same examples on both. So it cannot drift away from the real one without a test that fails.
- **Who may see what is proved on the real database only.** The stand-ins look at no **Right**.

| Contract | Stands in for it | Its test |
|---|---|---|
| `api`, `jobs`, `package` | `StandInBrain` | `brain/tests/` |
| `database` | `StandInDatabase` | `database/tests/` |
| `broker` | `StandInBroker` | `tests/test_contract_broker.py` |
| `fact` | `facts()` | `tests/test_contract_fact.py` |

`language` and `page` are forms: one side writes such a text and the other reads it, and nobody stands behind it.

## Doors

This is for whoever writes a test. Each call gives a new copy, so no test spoils what another one reads. The names below are the whole list.

### people.py

| Name | Takes | Gives |
|---|---|---|
| `id_of(name)` | `name: str` | `str`, a uuid. The same name has the same id in every run and in every file here |
| `accounts()` | nothing | `dict[str, dict]`, by name: `{"id": str, "name": str, "kind": "person" \| "group" \| "program" \| "worker", "email": str \| None}`. Every address ends in `@example.test` |
| `stands()` | nothing | `dict[str, str]`: the id of a **Group** or a **Node**, and that of the **Group** it stands in. What is not there stands in the **Group** its owner has for themselves |
| `rights()` | nothing | `list[dict]`: `{"who": id, "right": "see" \| "change" \| "keep", "group": id}` |
| `ALL`, `WORKER` | | the ids of «all» and of the **Account** of the **Brain** itself, the same in every **Brain** |
| `ONLY_LOOKS` | | the programs that may only see |

### nodes.py

| Name | Takes | Gives |
|---|---|---|
| `nodes()` | nothing | `dict[str, dict]`, by name: `{"id", "owner", "body"}` |
| `facts()` | nothing | `list[dict]`, one of each form of `shared/contracts/fact`, on Plan |

Among the **Nodes**: Plan, which only Anna sees; Handbook, which all of Acme see; Page, which all see; a long one; and three that are work for an agent,
those of the examples of `shared/contracts/jobs`: one that ends by itself, and one that listens.

### brain/

`StandInBrain(model=None, clock=None, given=None)`. `model`: a stand-in of model.py, or `{the **Node** of a job: its own}`. `given`: what is there before an install, in the words of `shared/contracts/package`.

| Name | Takes | Gives |
|---|---|---|
| `.ask(method, path, body=None, key=None, headers=None, seconds=30)` | `method, path: str`, `body: dict \| None`, `key: str \| None` | `Reply(status, headers, body)`. This is the form in which an agent and the installer ask any **Brain**. What would wait is answered at once with nothing new |
| `.asks()` | | many questions that wait at once, on one thread: `.put(name, method, path, body, key, seconds)`; `.next(seconds) -> (name, Reply) \| None` |
| `.key(who, account=None)` | `who`: a word of `shared/contracts/api/addresses.json`; `account`: a name of people.py | `str`, a made-up key that opens what this `who` opens, and nothing else |
| `.press(job)` | the id of a job | nothing: its person asked for it. Without it no job waits |
| `.hear(node, new)` | `node: id` that a job follows, `new: list[dict]` | nothing: this was said there, and whoever waits for it is answered |
| `.over(node)` | `node: id` | nothing: the meeting has ended |
| `.next(what, times=1)` | `"away"` or `"lost answer"` | nothing. The next questions get no answer, or are done and their answer is lost |
| `.asked` | | `list[Asked(method, path, body, who)]`, without the key |
| `.jobs` | | what became of the jobs: `.jobs[id]` with `.ended`, `.line`, `.place`; `.notes`, what was written; `.calls` |

### model.py

| Name | Takes | Gives |
|---|---|---|
| `StandInModel(turns, cents=0.1)` | one after another: `{"says": text}`, `{"calls": Tool, "inputs": dict, "thinks"?: text}`, `{"declines": True}`, `{"refuses": reason of the contract}` | a model that says what it was told to, each turn at this price. Asked more often than there are turns, it stops the test |
| `.ask_model(messages, tools)`, `.asked` | | a turn in the form of `/v1/model`; what each question was |

### agent.py

| Name | Takes | Gives |
|---|---|---|
| `StandInAgent(ask, key)` | `ask(method, path, body, key)`: how a **Brain** is asked, such as `StandInBrain.ask`; `key`: what opens `/v1/job` there | an agent that does what the model of the job says, and ends the job. One that lasts it puts down until what it follows is over, and then writes the one text of it |
| `.does_what_waits()` | | `int`: how many jobs it did. It asks once |
| `.work_until(stop)` | `stop: threading.Event` | nothing, when it has stopped |

### clock.py

`StandInClock(at="2030-01-01T09:00:00Z")`: called, it says the time in seconds, the form of `now` everywhere. `.go_on(seconds)` moves it, and whatever waited so long comes back. So being woken every few
minutes, silence and the end of a key are tried without waiting for them.

### service.py

| Name | Takes | Gives |
|---|---|---|
| `StandInService(answers)` | `{the name of a call: its answer, or an Exception}` | a service. `.asked: list[dict]`; `.away = True`: nobody answers |
| `StandInBroker(services=None, model=None)` | `services: {the name of a **Connection**: StandInService}`, `model`: a stand-in of model.py | a **Broker**, in the form of `shared/contracts/broker` |
| `StandInBroker.open(request, timeout)` | as the **Broker**'s place in `core/api/request/outside.py` | an open answer with `.status`, `.headers`, `.read()`; a status of 300 and more is raised, as the real one does |
| `StandInBroker.says` | `{the start of a path: (status, answer), or a function that makes that of the question}` | nothing: here the test answers itself, as at the paths where a person connects something. What is neither here nor in the contract nobody answers, as when the **Broker** is silent |
| `StandInBroker.asked`, `.paths()`, `.spent`, `.full_until` | | each path with its question, the paths alone, millionths of a dollar for each job, and until when the day of the **Brain** is spent, which a test sets |

The same number never goes out to a service twice, and gets the first answer again. Of a model one job asks each turn once, whatever the number; again it is `duplicate_request`. It holds no key and asks for none.

The doors of [database/](database/README.md) stand in its own page.
