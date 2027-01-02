# tools

What can be done with what is open. A person sees it as buttons, an **Agent** as a list, and both come through here.

- **Concern:** the call of a **Tool**, by a person's button and by an **Agent** alike.
- **Without it:** an **Agent** would be shown everything and choose badly, what a person must say yes to would be done without them, and no agent would get the key of a job.
- **With the others:** it has the **Steps** done by [steps](../steps/README.md), reads and writes by [nodes](../nodes/README.md), asks [language](../language/README.md) whether a **Tool** is whole and whether its `when` holds,
  [changes](../changes/README.md) to wait, [keys](../keys/README.md) for the key of a job, and [connections](../connections/README.md) which key may pay and which service stopped. [mcp](../mcp/README.md) asks it for **Agents**,
  [server](../server/README.md) for the page, for programs and for the page of the yes.
- **Tried alone:** in part. The [tests](#its-tests) need no database and no network: the doors that a call goes through are put aside one by one, and only the jobs are held against the examples of their
  [contract](../../../shared/contracts/jobs/README.md). Nothing here tries how the list of **Tools** is put together.

## Anna closes a task

Anna opens the task «Send the contract to Carl». Boris had brought a **Package** with a **Tool** for tasks: «Close».

```
1  which Tools fit a task that is open?       «Close», and not «Open again», for it is open       list.py, fits.py
2  Anna presses «Close»                       is all filled in that it asks for?                  call.py, inputs.py
3  has the task changed since Anna saw it?    then nothing is done, and Anna reads it again       call.py
4  does a person have to say yes first?       not here. For a payment the call would wait         call.py
5  its Steps are done                         one write: all of it, or nothing                    doing.py
6  what is open now, and what comes next?     a Tool may open what it made                        doing.py, session.py
```

Anna's Claude does the same by the same way. It is shown only what fits the open **Node**, because an **Agent** that is shown everything chooses badly.

A **Tool** gives nobody a **Right** they lack: each **Step** is asked of the database in the name of who called it. It is data and no code: its name, what it asks for, and **Steps** of a fixed list ([language](../language/README.md)).

## Anna's own agent takes a job

```
1  what waits for Anna?          first what the Brain knows, then what each Package described            waiting.py
2  what work is there for me?    only the jobs of Anna that it may change                                 taking_jobs.py
3  it takes one                  and gets a key for this one job. Nobody else gets it meanwhile          taking_jobs.py
4  what is this job?             what the Package said of it, and what stands in it                       job_form.py
5  who pays for it?              Anna by her own key, or the Brain, once she agreed                       payer.py
```

Or Anna gives her agent the link of one job. Then it asks for nothing and gets no key: it opens the link, and a **Tool** of the **Package** takes the job for its session ([doing.py](doing.py)).

## The files

Read these three with care:

- [call.py](call.py): **may this call be done**: is it whole, does it fit, does a person say yes first.
- [doing.py](doing.py): **doing it**: the **Steps**, the one write they make, and what changes for the session after it.
- [taking_jobs.py](taking_jobs.py): **how an agent comes to one job**, with a key or in a chat: what waits for it, that it alone has it, the sign that it is still at it, and putting it down.

Which **Tools** there are:

- [list.py](list.py): **which Tools the caller has now**.
- [fits.py](fits.py): **does a Tool fit** what is open.
- [names.py](names.py): **what each is called by**, for two **Packages** may have called theirs the same.
- [always_there.py](always_there.py): **the Tools that everybody has**, such as `find` and `open`, in words. [general.py](general.py): **what those do**. Two files, for the list needs the words, and `open` needs the list.

What belongs to a call:

- [refused.py](refused.py): **what was refused, in words one can act on**: which input is wrong, or what is not open and who can open it.
- [inputs.py](inputs.py): **what was filled in**, held against what the **Tool** asks for.
- [session.py](session.py): **what an agent has open, and which job it has**. It stands in the database, so a restart changes nothing.
- [job_form.py](job_form.py): **what a job is**: what its **Package** declared, and what stands in its **Node**.
- [payer.py](payer.py): **who pays** for what the agent beside the core does, and for which model: the person, the **Brain**, or nobody.
- [site.py](site.py): **the pages of the site that a job names**, as lines of text. It reads the internet, and nothing of it is kept.
- [waiting.py](waiting.py): **what waits for the caller**, of every sort: what the core knows, and what each **Package** described.

## What always holds

- **A Tool either reads or writes.** One that writes does it in one write.
- **Nobody writes over what they have not seen.** A call says which version was read. When it is another one by now, nothing is done.
- **The same call twice is done once.**
- **What a person must say yes to waits for them**, and is done only while the **Tool** and the **Node** are still as they were when it was asked.
- **A Tool is the hand of whoever presses it.** It may what they may, and no more than its **Package** may in that **Group**. The database says both.
- **A broken Tool takes no other with it.** It is left out of the list and noted in the log by its id. One that could never work is refused already when it is written.
- **What somebody wrote comes to an agent as data.** What a **Package** says of its **Tool** stands between quotation marks, and a text that is not trusted says so.
- **A job has one at work.** Whoever lost it, because they were silent too long, writes nothing in it any more.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

`caller`, `after`, `most`, ids and times are as in [nodes](../nodes/README.md), and so are the refusals 400 `invalid`, 401 `sign_in` and 503 `busy`. The session a caller works in is `caller.session`; without one nothing is open, and
only what needs nothing open is offered.

### Which Tools: list.py

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `tools_for(caller, open_node=None)` | the id of the open **Node** | `[{name, tool?, text, inputs, reads, confirm, needs_open_rev}]`. `name` is what it is called by, with its **Package** before it when two are called the same; `tool` its **Node**, absent for a general one; `inputs` a JSON schema; `reads`: it changes nothing; `confirm`: a person says yes first, in this session; for `write` too, in a job that asks first; `needs_open_rev`: it changes the open **Node**, so its call says which version of it was read | never for an `open_node` the caller no longer sees: then nothing is open |

- What a **Package** says of its **Tool** stands in `text` between quotation marks, 300 signs at the most. When the **Tool** is not everybody's, the Brain says before it whose it is.
- What is installed for everybody keeps its plain name. What a **Group** installed keeps it while no other has it; else it is `<package>__<name>__<end of the id of the Group>`. In a job its own **Tools** have the plain names before any other, for the job says these.
- In a job, the **Tools** of the job itself are for the **Node** that is the job, whatever is open. They take no id. Those that hear are told where. Only a **Tool** that the Brain
  trusts can be one of them.

### Calling: call.py

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `call_tool(caller, name, inputs, request=None, open_rev=None, seen=None, group=None, first=None, open_node=None)` | a name from `tools_for`, or the id of a **Tool**; what was filled in; the number of the request; the version of the open **Node** that the caller read. `open_node`: which that is, from a page, which has no session. `seen`, `group`, `first`: only from the page of the yes, below | `{tool, results: [one for each step], told?, open?, job?, until?, reached?, again?, already?}`; or, when only a person may confirm, `{tool, waits: id, confirm: address}`; of a general **Tool**, what its door gives; or a `Waits` | 400 `invalid` with `inputs: [{name, why}]`; 404 `not_found` for a **Tool** that is not there or not offered to me; 409 `ambiguous` with `names`, `does_not_fit` with why, `changed`, with `rev` when it is about `open_rev`; `taken` with the name of who has the job; `over` for a job that is no more; 403 `not_allowed`; as each step |

- The **Steps** that write gather what they want to write, and it goes in as a whole or not at all.
- `told`, when there is something: the sentences of `tell` in the steps, each once. Not when the same request is answered again, and not with `already`.
- `results` has one answer for each step; for one that is done for each of many, a list.
- **`open_rev`** is the `rev` that came with the open **Node** when the caller read it. A **Tool** that edits that **Node** is refused without it, 400 `invalid`, and any **Tool** when the
  **Node** is another version by now: 409 `changed` with the `rev` of now. The **Tools** of the job itself do not need it: they are for the job, which nobody else has meanwhile.
- The open **Node** is asked twice, before the steps and in the write itself. If it changed in between, nothing is written: 409 `changed`.
- The same request twice is done once. `already`: what the **Tool** would have made is there, so nothing was written.
- A step that waits stands alone in its **Tool**. The answer is then a `Waits`, and no thread is held.
- What a **Tool** may is asked of the database at each of its reads and in its write; here nothing of that is asked. One that an **Agent** calls at a job stays in the **Group** of that job.
- If the **Tool** takes a job or ends one (`lease`), that is in the same write, so neither stands without the other. `job` says which job the session has now; when it was
  taken, `until` says how long without a sign of life, and `reached` how far the one before got. A chat has its job as a key does: nobody else gets it meanwhile, but the same person in a new chat goes on with it there, the **Tool** `reached`
  prolongs it, and it writes how the work goes. What was asked for stands in a **Node** that nobody changes. When it lost the job, by silence, to a newer chat of its person or because a press took it back, it writes nothing there, 409 `over` or `taken`, until it
  takes it anew or puts it down. If it opens a **Node**,
  that is done after the write, and `open` says so. What cannot be opened or asked after the write changes nothing of it: `open` is null then, `job` is not there, and the answer stays an answer.
- What takes or ends a job needs a session: without one it is refused before anything is written, 400 `invalid`. A person at the browser has none, and needs none for the rest: what a **Tool** made for them the page opens
  by itself, and for a **Tool** with `on` the page says in `open` which **Node** is meant. In a session that is known, so `open` is refused there.
- The key of a job takes no other: 409 `does_not_fit`. When it has
  put down its own, every call after that is refused, 409 `over`, the same request again too.

**A person says yes first**: always, when the **Tool** says `confirm`; and in a job that `asks_first`, for everything that changes something but the job's own **Tools**, `write` too. A **Setting** too, but for one that is for the person alone and risks nothing.

- The call is kept by `nodes/yes.py`, once for one number. The same request again says how it stands: it still waits, or 403 `said_no`, 410 `too_late`. After a
  yes it gives the answer of what was done, with `again`, to a program too; 409 `already_done` only when that answer is no longer kept, or the **Tool** only reads.
- What waits has `does`: `{name, inputs, seen, group}`. `name` is the id of the **Tool**, or the name of a general one; `group` is where it was asked, and there it is done. On a yes `server/confirm.py` calls `call_tool(person, **does, request=…, first=…)` with a caller whose `through` is `confirm`;
  `first(base)` notes the yes in the write itself. Nobody else may give `seen` and `first`: 403 `not_pressed`.
- `seen` is the **Tool** and the open **Node**, each with its version. If one of them has changed since: 409 `changed`.
- A **Tool** that asks for a secret cannot wait, for what waits is kept; nor one that takes or ends a job, for the page of the yes has no session: 409 `does_not_fit`. One that opens a
  **Node** opens it when whoever asked comes again and hears the answer.
- If what the person allowed is there already, nothing is written, and the question is closed all the same.

### The work of an agent: session.py

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `begin(caller)` | | the id of a new session | |
| `open_node(caller, session, node)` | | `{open}` | 404 `not_found` for a **Node**; 404 `no_session` when the session is over or not mine |
| `at_a_job(caller) -> bool` | | by the key of one, or in a chat that has one | as `now_in` |
| `in_session(caller, said) -> Caller` | `said`: the session that a program says it works in, or None | the caller, in that session. A job has its own and no other | 404 `no_session` |
| `now_in(caller) -> Now` | | `open`, `job` and `job_rev` of the session, each None when there is none; all None without a session | 404 `no_session`; 409 `over` for the key of a job that is over |
| `when_opened(tell)` | `tell(session)`, which comes back at once | nothing. From then on it is called when a session has something else open, or another job; only in this process | |

A job is taken and put down in [taking_jobs.py](taking_jobs.py), below.

### Taking a job: taking_jobs.py

The form of a job and of every answer, and how it all goes together, stand in [jobs](../../../shared/contracts/jobs/README.md).

| Door | Who calls it | What for |
|---|---|---|
| `waiting_work(caller, seconds=0) -> dict \| Waits` | server, `GET /v1/job` | what waits for this agent, the oldest first |
| `why_untaken(caller, node) -> str \| None` | server, `GET /v1/node` | why nobody takes this job that waits: its person has not said yes, nobody asks for it as it stands now, or somebody sees it who is not in its **Group**, and who, as far as the caller sees them |
| `key_for(caller, node) -> dict` | server, `POST /v1/job` | takes this job, and gives a key for it and the job. Taken by one alone |
| `terms_in_chat(caller, node) -> dict` | `doing.py`, before the write in which a chat takes this job | what the database holds it to: which fields it may write there, and what ends it |
| `go_on(base, session, place) -> dict` | `doing.py`, for the **Tool** whose part is `reached`, in the write of the **Tool** and before its **Steps** | still there, and this far |
| `take`, `leave`, `who_has_it`, `puts_down_what_it_lost` | `doing.py` | a **Tool** takes the job for a chat, or puts it down, in the write of its last word; who has one that is taken; putting down what a chat lost by silence |
| `beside_heard(caller, tool) -> dict` | [mcp](../mcp/README.md), after a **Tool** by which a job hears | whether all is over, and whether anything is written before that |

What each refuses stands at the function. The key is made in the same write in which the job is taken, so there is never one without the other. How the job is done is read after that, as
whoever has the job sees it: in the one **Group** it works in.

### Who pays: payer.py

The person's own key goes first, always, and so does an agent of their own that they gave the job to. Only for whoever chose no model anywhere the key of the **Brain** pays, and only once they said yes, by their own press, to what
is read for it going to whoever makes the model. What an agent asked for is paid by nobody.

Which model pays, the person says. For a job they pressed for it may stand on the job. Else, and for one an **Automation** made, it stands on a **Node** of their own that they wrote by their own press. Without it the agent
beside the core is refused the job, and an agent with a model of its own may still take it.

| Door | Gives |
|---|---|
| `who_pays(caller)` | for the page, `GET /v1/payer`: the form `payer` of [api](../../../shared/contracts/api/README.md) |
| `can_pay()` | the Connection of the key that pays now, or None |
| `paying()` | the same with what it spent today and this month, and until when its day is full |
| `ask_anew(key)` | nothing: the **Broker** refused, so it is asked again before the next job is named |

### The site of a job: site.py

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `site.read_site` | `caller, job`: the id of the job | `{pages: [{address, lines}], elsewhere: [address], pictures: [address]}`: of the site this job names, and of no other, the first page and up to fourteen more of its own, one after the other, a second apart or as slowly as its robots.txt asks. `elsewhere`: where each of them leads to outside. `pictures`: those by which the first page lets itself be known, the best first. No pages: it did not open, or its robots.txt lets no program in | 404 `not_found`: it is no job for one question |

### What a job is: job_form.py

What a job is stands in `job_form.py`: `work_of` says what a **Package** declared of this very job, for one **Kind** may be several sorts of job and the links of the **Node** tell which;
`part_in_job` says which part a **Tool** has in it, such as `reached`, `done` or `hear`.

### What waits: waiting.py

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `waiting_for(caller)` | | `[{name, title, nodes: [{id, kind, title, at}], more, unread?}]`: first what the core says, in the order `failed`, `invited`, `stopped`, `going`, then what each **Package** described, by name | never for one part that could not be read: that part comes with `unread: true` and no `nodes`, which is not «nothing waits» |

- `failed`: an **Automation** of a **Group** I keep whose last run failed. `invited`: somebody asks me into a **Group**, or asks to be let into mine. I do not see it yet: `accept` or `decline` its `id`; only for the person themselves, not for a program or in a session.
  `stopped`: a **Connection** of mine that does not work, and why is known. `going`: a **Group** I see that goes with somebody who asked to be erased, its name and the day; only for the person themselves.
- A **Package** describes a part as data, `waiting:<name>`. The core knows no **Kind** of a **Package**.

| Field | What it says |
|---|---|
| `title` | the name of the part. Left out: what stands after `waiting:` |
| `kind`, `where` | which **Nodes**, as `find` takes them. In `where`, `trigger.person` is the person for whom is asked, `inputs.groups` their **Groups** |
| `show` | the fields that make the title of a line, one or a list. Left out: `title`, or else `name` |
| `most` | how many lines. Left out: 20 |

### Tools that are always there: general.py

Each only hands over to a door. No **Package** brings a second one of these. What each says of itself and asks for stands in `always_there.TOOLS`, by its name; `always_there.OPEN_REV` is the
form of `open_rev`, which [mcp](../mcp/README.md) puts among the inputs of a **Tool** that changes the open **Node**.

| Tool | Inputs | Gives |
|---|---|---|
| `whoami` | | `who_am_i`, with `open` and `job` of the session. Outside a job [mcp](../mcp/README.md) puts `waiting` beside it |
| `open` | `node`: an id, a name, or an address of this **Brain** in which the id stands, such as `/?job=<id>`; `within` | `get_node`; in a session it is then the open one, and its **Tools** come with it |
| `open_many` | `nodes`: up to 50 ids; `fields` | `get_nodes` |
| `read_on` | `node`, `field`; `from`: a letter of it | `{id, rev, field, from, letters, text, next?}`: one field that is too long for an answer, part by part, until there is no `next`; what is no text is read as JSON. 404 `not_found` for a field that is not there |
| `read_revision` | `node`, `rev` | `get_text_at` |
| `find` | `kind`, `words`, `where`, `in`, `right_of`, `linked`, `order`, `ended`, `fields`, `after`, `most` | `find` |
| `walk` | `node`, `kind`, `way`, `depth`, `after`, `most` | `walk` |
| `count` | `where`, `by`, `bucket`, `of` | `tally` |
| `changes` | `after`: the place of the last answer; `nodes`; `wait`: seconds, 25 at the most | `{changes, place, more, all_again}`: `changes_since`, or `next_changes` with `wait` |
| `get_file` | `node` | `{type, size, content}`, base64; past the Setting 413 `too_big` with the address to load it from |
| `settings` | `at`: a **Group**, `all`, or left out for oneself; `key`: only this one | `{at, settings, unread?}`: value, usual value, bounds, what each means, what a change risks, who set it and when |
| `change_setting` | `key`; `value` or `take_back`; `at`; `for`: a limit for this one in the **Group** `at`; `request` | `{waits, confirm}`, for a person says yes first; asked again after it, `{key, at, was, value}`; `already` when nothing would change |
| `write` | `ops`, `request`, `try_only` | `write` |
| `call_tool` | `name`, `inputs`, `request`, `open_rev` | `call_tool` of call.py: a **Tool** that fits but is not in the list of a program that keeps an old one |

The **Nodes** in an answer to an agent, of the **Tools** of **Packages** too, and a file, are at most `tool_answer_bytes` long; `left_out` and `unread` say what did not fit, and `read_on` reads a field of it. The **Tools**
that `open` names come beside them. `changes` gives 100 at once and says when there are `more`. What a service said is given whole, for a part of it would be taken for all of it.

## Its tests

- [test_call.py](tests/test_call.py): what would write twice, write over what somebody else wrote, do without a yes what needs one, or let a **Tool** do more than it was offered for.
- [test_contract_jobs.py](tests/test_contract_jobs.py): the examples of [jobs](../../../shared/contracts/jobs/README.md), from the side that gives; and who pays for a job.
- [test_names.py](tests/test_names.py), [test_inputs.py](tests/test_inputs.py): a name never comes to mean another **Tool**; all that is filled in wrongly is named at once.
- [test_site.py](tests/test_site.py): what a site forbids is not opened, and it is read as slowly as it asks.
- [test_payer.py](tests/test_payer.py), [test_waiting.py](tests/test_waiting.py): a **Broker** that is silent is no missing key; a part that could not be read is not «nothing waits».
