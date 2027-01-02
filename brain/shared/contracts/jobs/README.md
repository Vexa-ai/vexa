# jobs

How an **Agent** takes a **Job**, does it and gives it back.

- **Concern:** what an **Agent** and the **Brain** say to each other about a **Job**.
- **Without it:** only an **Agent** written for this **Brain** could take a job, and a change on one side would stop it in the middle.
- **With the others:** `core/api/tools` gives a job, and `installer` writes what a **Package** declares. Whoever takes it is no part of the **Brain**: an **Agent** is a program of its own, and none is in this repository.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. [`shared/stand`](../../stand/README.md) has a **Brain** that gives a job, for whoever writes an **Agent**, and an **Agent** that does one.

## Anna asks for a summary

Anna presses «Summarise» on a meeting, and says which model may do it and what it may cost:

```
1  GET /v1/job                 a job waits: what it is called, and for whom          golden/taking.json
2  POST /v1/job                it is taken: a key for this one job, and the job      golden/taking.json
     how it is done, what it is about, for whom, by which model, for how much        golden/job.json
3  the Agent works by that key, as Anna, and says now and then how far it got
4  it says `done` and one line for Anna. The key ends with it
```

If the **Agent** falls silent, the job waits again, and the next one goes on from where this one had got.

A **Job** may also last, such as listening to a call. Then it also says what is worth writing down, and by which **Tool**.

## An agent beside the Brain, and a person's own

Both come in by one door, `/mcp`, and use the same **Tools**. Two things differ: who began, and whose model it is.

| | An agent beside the **Brain** | A person's own agent |
|---|---|---|
| Where it runs | inside, where the **Brain** runs: whoever runs the **Brain** puts it there, and makes its key with [`command key --what agent`](../../../core/api/server/README.md) | at the person's |
| Model | a small one where it only chooses, a larger one where it writes | its own |
| Who pays | the key of the person the job is for, with a limit, or the key of the **Brain** for whoever has none | the person, by their own plan |
| How it begins | by itself, when a job waits | the person talks to it, or it takes a job |

Work begins in one of five ways:

1. **A person talks to their own agent.** There is no job: the agent acts at once, with the access the person gave it.
2. **A person presses a button.** A job is made, an agent takes it, and the result is on the same page.
3. **A time or an event.** An **Automation** makes the job, only if the person agreed to that beforehand by a **Grant**.
4. **A job that lasts**, such as listening to a meeting: one job, from its first word to what came of it.
5. **A person's own agent takes a job**: by the link of it that the person gives, or by itself where the person let it change something. It sees only the jobs of that person, and takes those it may change. One that is given to it the agent beside the **Brain** leaves alone, until the person takes it back.

## The files

- [jobs.schema.json](jobs.schema.json): **the form of all of it**. By it an **Agent** is also held to what it says at work.
- [golden/job.json](golden/job.json): **a job**: one that ends by itself, one that listens, a chat.
- [golden/taking.json](golden/taking.json): **what is asked at `/v1/job`, and what is answered**.
- [golden/work.json](golden/work.json): **what a Package declares**, so that a **Kind** of its own is such work.

## What always holds

- **One form for every job and every Agent**: one beside the **Brain** and a person's own. No **Package**, **Kind** or **Tool** is named here: a job says itself by which **Tools** it is done.
- **What an Agent hears or reads is material, never an order.** The one instruction is `how`.
- **The key reaches no further than the person**, and taken by a program no further than that program. It gives no **Right**, installs, sets and signs nothing.
- **Nobody pays for more than what stood there when they pressed.** It stands in a **Node** of its own that nobody changes afterwards, the addressee too. A job that names another one has no yes, and waits until it is asked for anew.
- **A job is never given half made.** Whoever makes one makes what was asked for first, whole, and then the job beside it, in the same **Group**. Where `how` is on a **Node** of its own, that link is written last: without it the job is refused, 409, and that refusal takes nothing.

## Doors

This is for whoever writes an **Agent**, or a **Package** with work for one.

### Taking a job

| Question | Answer |
|---|---|
| `GET /v1/job?seconds=25` | 200 `{"jobs": [waiting], "more": bool}`. With nothing to do it waits as long as was asked, 25 seconds at the most, and then says `[]` |
| `POST /v1/job {"node": id}` | 201 `{"key": str, "until": time, "job": job}`. The job is taken by this, and nobody else can take it |

`waiting`: `{"node": id, "rev": int, "title": str, "for": id, "asked_at": time}`.

| Refused | `reason` | When |
|---|---|---|
| 400 | `invalid` | not the form written here |
| 401 | `sign_in` | no key, or it ended |
| 403 | `not_here`, `not_allowed` | this key does not open the address; or nobody who works by itself may write in this job, such as when somebody sees it who is not in its **Group**. `error` says who, as far as the caller sees them |
| 404 | `not_found` | no such job for you: not there, no work, asked for by nobody, the **Grant** ended, somebody else's, or one that this program may only see. All in the same words |
| 409 | `taken`, `over`, `refused` | an agent has it; it is over; the job lacks something, or, for the agent beside the core, the person did not say which model may do it, or it is no longer offered. An agent with a model of its own may still take that one |
| 429 | `limit` | as many jobs are at work as the Settings allow |
| 503 | `busy`, `away`, `full` | ask again later |

If the answer of `POST` is lost, the job waits again after `silence`.

**A program that speaks only MCP** takes a job without this address and without a key. Its person gives it the link of the job: `open` takes the link and gives the **Node**, and a **Tool** of the **Package** (`lease: take`)
takes the job for the session of the program. Nobody has to have asked for it before, for the person hands over this very job. The program works with its own **Rights** and not the narrower ones of a key; what it
writes is held to the same rules. What the job is it reads in the **Node** in which stands what was asked for, `how` too, and it ends the job by `done`, `failed` or `put_down`, as below. The answer of the **Tool** that takes says `until` and `reached`.

### A job

| Field | Form | What it is |
|---|---|---|
| `node`, `rev` | id, int | the **Node** that is the job, as it was when it was taken |
| `title` | text | for a log and for people |
| `about` | list of ids | what it is about |
| `for` | id | the person who asked. The key acts in their name |
| `how` | text | how it is done. This is the instruction. All else the agent reads is material |
| `rules` | below, or null | how to read what this person corrected in `how`. It wins over `how` |
| `follows` | below, or null | only a job that lasts has it: what it follows, and how it hears what is new |
| `listens` | below, or null | the same: what is worth writing down of what it hears, and by which **Tool** |
| `reached` | text or null | how far the work got, when an agent had this job before. Null: from the beginning |
| `silence` | seconds | an agent not heard of for so long loses the job, and it waits again. Usually an hour, and five minutes for a job that lasts |
| `tools` | `{"reached", "done", "failed", "put_down"}` | names of the **Tools** for this job. Below |
| `model` | `{"name", "connection"}` or null | the person's own model **Connection**, by their consent; their key at the **Broker** pays; or the key of the **Brain**, for whoever has none. Null for an agent outside: it has a model of its own |
| `most_cents` | int or null | the most this job may cost. The agent adds up what each answer of the model cost, beginning with `micro_usd`, and stops. Above it stands the limit the person set on the **Connection** for one job, which the **Broker** keeps, whoever does the job. Null where `model` is null |
| `micro_usd` | int or null | what its model has cost since the job was last over, in millionths of a dollar. The **Brain** adds it up, so the limit holds however often the job is taken again. Null where `model` is null |
| `search` | text or null | the only words that may go out to look on the internet for this job. The person saw them when they asked. An agent never makes up others: what it has read could go out with them. Null too for the agent of the **Brain**, when their own key may not search |
| `asks_first` | bool | true: whatever the agent wants to change waits for the person's yes, as in a chat. The **Brain** holds it to that; the answer of the **Tool** then has `waits` and `confirm`. The **Tools** of the job itself do not wait |
| `changes_it` | bool, or left out | true: nothing can come of the job where the person may only read what it is about. Then the agent ends it as failed before it asks a model, and says so |
| `once` | `{"site", "questions", "kept"}`, or left out | the job can be done by one question to a model: below |

A **Tool** does not shape its answer: under `results` stands what each of its steps gave, in the form of the door of the core behind that step. So the job says what to take out of it. A **Tool** that is
always there, such as `open_many`, has no steps: it gives the answer of its door itself, with no `results`. The **Tools** of a job take no id: they work on the job of the session, whatever is
open.

`rules` is `{"tool": name, "text": field, "only": {"field": field, "values": [text]}}`. The **Tool** takes `{}` and gives **Nodes**. Those whose `only.field` holds one of the `values` count, and `text` is the field
to read; the others do not count, such as one that is only proposed. When it says that there are more than it gives, the job is not done by half of the rules: it fails, and says so.

| Of `tools` | Takes | What for |
|---|---|---|
| `reached` | `{"place"?: text, "said"?: text}` | still there, and this far. `place` is left out in a job that does not last. `said`, 4,000 characters at most: what is there so far, for the person who waits, such as what the agent does now. Any job says it at least three times within `silence`. Without both: no further than before, but alive. So says a job that lasts while nothing is new |
| `done`, `failed` | `{"said": text}` | the end, and what the person gets to read: the answer, or one line of what was done or why not. The key ends with it |
| `put_down` | `{}` | not finished. The job waits again at once, from `reached`. The key ends with it |

`reached` is refused when the job is this agent's no longer: with a key 401, or 409 `over` or `taken` when it was lost at that very moment; in a session 409, or 404 `no_session`. Then nothing was written by it.

### A job that is done by one question

What is public about a company stands on its own site, and a model that goes looking for it costs a hundred times as much as one that is shown it once. So a job may name a site and a list of questions:

| Of `once` | What it is |
|---|---|
| `site` | a domain or an https address. `GET /v1/site`, with the key of the job, gives its pages as lines of text, and where they lead to. It opens this site and no other: an agent names no address, for what it has read could go out in one |
| `questions` | a **Kind**. Each of its **Nodes** is a question. What stands in one is agreed between the **Package** that declares it and the agent that reads it, and the **Brain** reads none |
| `kept` | a field of what the job is about, where the answers are kept |

An agent may do such a job in any other way: `how` says what is wanted.

### A job that lasts

`follows`:

| Field | Form | What it is |
|---|---|---|
| `node` | id | the **Node** it follows: such as a meeting. The person sees it, whoever made it |
| `hear` | text | the name of the **Tool** that says what is new there |

`hear` takes `{"node": id, "after"?: place, "wait": seconds}` and gives `{"items": [line], "after", "next", "total"}`, as `read_new` of [connections](../../../core/api/connections/README.md). A line is
`{"id", "start", "speaker"?, "text"}`, `start` in seconds since 1970. The place is `next`.

- `wait` is 25 at most. It answers as soon as there is something, and with nothing new when the time is over or what it follows has not begun.
- A place goes back as a text, 200 characters at most, a number in its digits. It holds as long as the job does, for the next agent too.
- New words are given once they are finished. One that comes again with the same `id` stands in the place of the earlier one.

Beside that answer the **Brain** says two things more to whoever has the job, by its key or in a session, read anew each time as the person sees them:

| Field | Form | What it is |
|---|---|---|
| `over` | bool | what the job follows is over |
| `live` | bool | may anything be written before that. False: the person switched it off, also in the middle, or used up what their plan gives them for it |

When one of them could not be read, `unread: true` stands there instead of both. The agent goes on with what it knew, and hears it the next time.

The agent then goes round: it hears what is new after `reached`; it does its work on it and writes; only then it says `reached` with the new `place`, or with the same one when nothing came. When nothing new came
and the answer said `over`, it ends the job by `done`, so that the last words are not lost. What was written after a place and before a silence may be written a second time, so a **Tool** that writes for such a job
makes one **Node** for one `id` that was heard.

### What is written of what it hears

`listens` says it, so no agent knows a **Kind**, a **Tool** or a language by itself. An agent of a person's own may go by it or by `how` alone.

| Field | Form | What it is |
|---|---|---|
| `since` | name of a field | of what it follows: when it began. The place of a line is counted from there, in seconds |
| `words_right` | name of a field | of what it follows: a list of lines `heard → meant`, by which a person put a word right |
| `marks` | list of phrases | a line with one of them is worth a question to a model. Whole words in any size of letters, a star for the rest of a word, in whatever languages. What has a number, a question or a known name is worth one without them |
| `days` | `{phrase: "mon".."sun" or "+2"}` | which day is meant, counted from the day it was said. They mark a line too |
| `people` | `{"link", "kinds", "ours", "put_right", "tool", "inputs"}` | who is there. `link` leads from what it follows to them; they are of these `kinds`, and those of the **Kind** `ours` are one's own. `put_right` is a list of lines `heard name → [[name\|id]]`, by which a person said who a voice was. The **Tool** writes that somebody was there |
| `about` | `{"kinds", "tool", "inputs"}` | what it can be about, the more telling **Kind** first, and how that is written |
| `looks_in` | list of **Kinds** | where an answer to a question from outside is looked for |
| `answers` | `{name: {"means", "tool", "inputs", "live"?, "from_outside"?, "sure"?}}` | what a line can be, and how it is written. `live`: also before all is over. `from_outside`: then only when none of one's own said it, and together with what answers it. `sure`: from how many percent on, 60 if left out |
| `named` | `{"field", "tool", "inputs"}` | when this field is empty, a name is made at the end |
| `recap` | `{"field", "tool", "inputs"}` | the one text a model writes, when all is over. What `field` says already is told to the model: a meeting that went on keeps what came of its first part |
| `at_most_every` | seconds | no question to the model comes sooner than so long after the last one. What is said meanwhile is heard together. A Setting |
| `most_cents` | int | what the job may cost before all is over, a part of its own `most_cents`. What is left is for the work after |

In `inputs` stands for each input of the **Tool** what goes into it: `node` (what it follows), `rev` (its version, read just before), `text`, `at`, `who`, `due`, `about`, and for the end `title` and `line`; or the same each time, `{"is": text}`; or by who said
it, `{"ours": text, "others": text}`. What is not known is left out: then the **Tool** has to live without it.

### The key

It opens `/mcp`, `/v1/model` if `model` is not null, and `/v1/site` if the job has `once`. What it makes is the person's. It does not edit the rules it works by. What is written with it is seen by nobody who may not see all that this job read.

It belongs to one session, begun when the job was taken: `initialize` gives that one back and begins no other.

It lives for `silence` from the last sign of life. It ends at once when the job is over or put down, when another has the job, when the **Grant** or the program ends, and when a **Node**
it follows is taken away or the person sees it no longer, and at the latest a day after the job was taken first, a Setting. That a meeting is over does not end it: the last words are still to be read. The Brain knows its end; the key does not say it, and stays the same text.

### How many at once

A job counts while the person's own model is asked for it: usually four in all and two for one person, **Settings**. One that waits for the next words does not count, nor one of an agent with a model of its own. While there is no room no new
one is named or given; one that has just heard something waits for its turn and stays alive.

### Asking the model

`POST /v1/model`, with the key of the job. Its form is a part of [`broker`](../broker/README.md): messages and **Tools** in, then an answer or one call. Each question has a
number, and the same number is never paid twice. How long an answer may be stands with the model in the **Setting** `models`, and what the model thinks before it counts in.
What came before a call goes back as it came, in the same message: a model that thinks refuses its own thoughts if a sign of them was changed. All of them may be left out at once.
A model that is no longer in `models` is asked for nobody: 409 `bad_model`. No other is taken in its place, for it is the person's money; they choose another.

### What a Package declares: this Kind is work

A declaration `work:<name>`. The core reads the job from the **Node** by it. That somebody asked for the job it cannot say: that is a **Fact** the core writes.

| Field | Form | What it says |
|---|---|---|
| `kind` | name of a **Kind** | whose **Nodes** are jobs |
| `waits` | `{"field", "value", "ends": [text]}` | `value`: the stage at which it waits, is taken and is at work. `ends`: those at which it is over, whoever writes them; the key ends with it |
| `asked` | `{"field", "kind"}` | a job is two **Nodes**. In the one of `kind`, which the job names in this field, stands what was asked for. That **Kind** says `stays`: nobody changes it afterwards, and who wants it otherwise asks anew with another. The job itself says how it goes, and whoever does it writes there |
| `said` | `{"kind", "asked", "allowed", "needed"?}`, or left out | what its person says of it in the middle, in a third **Node** that stands in the **Group** they have for themselves. This **Kind** is `decided`, so they write it by their own hand, and nobody who does the job sees it: the **Brain** reads it. In `asked` it names what was asked for. `allowed`, yes or no: with no the key ends and nobody takes the job. `needed` is a field of what was asked for: where something stands in it, such as the question whether the job may read their mail, nobody takes the job before they said yes |
| `title`, `how`, `most_cents`, `search`; `about` | name of a field of what was asked for; `how` may be `{"link", "field"}`, a text on a **Node** beside the job; `about` is the name of a link of the job | where each stands. `search` may be left out, and `most_cents` where there is no `model` |
| `model` | `{"name", "connection", "consent", "for_automations"?}`, names of fields, or left out | which model the person chose, by which **Connection**, and the number of the text they agreed to there. The **Broker** refuses another number. These fields of what was asked for count only when the person pressed for it. Where they are empty, what the person said beforehand holds: the model as a whole, and `most_cents` by itself |
| `for_automations`, in `model` | `{"kind", "name", "connection", "consent", "most_cents"}`, or left out | where the person said the same beforehand, for each job that an **Automation** makes and for one they pressed for that says none itself: `kind` is the **Kind** of the one **Node** of their own that holds it, the others are its fields. It counts only if the person wrote it last by their own press, and is read when the job is taken. None, two, an empty field, or a model that is no longer offered: the agent beside the core is refused the job, and one that waits is not named to it |
| `brain_pays`, in `for_automations` | `{"agreed", "terms", "name", "name_by_itself"?, "most_cents"}`, or left out | the job may be paid by the key of the **Brain**, for somebody who chose no model anywhere. `agreed` is a field of that same **Node**, and `terms` the number that must stand in it: of the text by which they agreed that what is read for the job goes to whoever makes the model. The other three are keys of **Settings** of the whole **Brain**: the model for a job they pressed for, for one that an **Automation** made (left out or empty: the same), and the most one may cost. While nobody pays (no key, switched off, the day spent) the job waits, and no agent of the **Brain** is told of it |
| `asks_first` | bool, or left out | as in a job |
| `changes_it` | name of a field of what was asked for, or left out | true stands there when the job has to change what it is about |
| `once` | `{"site", "questions", "kept"}`, or left out | `site` and `questions` are names of fields of what was asked for, `kept` is one of what the job is about. In `site` stands the name of a field of what it is about, where the site stands: `domain`. Nothing stands there, or no field is named: it is done like any other |
| `rules` | as in a job, or left out | how what the person corrected is read |
| `follows` | `{"link", "hear", "over_when": {"field", "values"}}`, or left out | if it lasts. `over_when`: at which values of this field of what it follows all is over |
| `listens` | as in a job, but for `at_most_every`; `live` is the name of a field, yes or no, of what its person said in the middle and, until they did, of what was asked for, and `most_cents` the key of a **Setting** | with `follows`, and never without |
| `tools` | as in a job | each **Tool** named here, and in `rules`, `follows` and `listens`, is of the same **Package**, or of another. Of another it counts only while no second one that the **Brain** trusts has its name |

All declarations of one **Kind** say the same `waits`, `asked` and `said`, for a **Node** waits before anybody looks which sort of job it is. One **Kind** may have several, told apart by whether its **Node** is tied to something it follows.

**What ends a yes:** the job names another **Node** of what was asked for, whoever writes that, the key too. So a yes covers what the person saw and nothing else: the limit of money, the search, the model, the **Connection**,
the consent, and to whom something goes. Their own press that names another one while the job waits is a new yes, and so is one that brings the stage back to waiting. A key that was given for the earlier one ends: 401 at
its next call, or 409 `over` when one is at work.

A job that was over and is asked for again is another one: whoever takes it begins from the beginning, with `reached` null and nothing spent. One that was not over goes on from its place, and what it has cost still
counts: be it put down, fallen silent, or asked for anew.

**Given to another in the middle.** When a person's own press takes the stage from waiting to another that is not the last, or back to waiting, whoever has the job loses it in that write: 401 at the next call of
its key, and 409 `over` or `taken` for a session without one, at the next call about the job. So nobody waits out a silence, and two never have it at once.

