# work

What happens in the **Brain** while nobody is at the keyboard: **Automations** run, and agents do **Jobs**.

- **Concern:** the work that waits until somebody takes it.
- **Without it:** no **Automation** would run, and two agents would do one **Job**.
- **With the others:** the **Worker** and the agents ask it, through the API. Whose **Right** and whose **Grant** still hold it asks of [access](../access/README.md), and what is installed of [packages](../packages/README.md).
  How an agent works with the **Brain** from its own side: [jobs](../../../shared/contracts/jobs/README.md).
- **Tried alone:** **Runs**, **Jobs** and limits each by a test of their own, on a new database up to this folder ([tests](tests/README.md)). What comes before it is real: nothing stands in.

## An Automation runs, from start to end

A meeting of Anna's is over. Anna once set up an **Automation** that writes a summary after each meeting. This is what happens, and which file does it:

```
1  the Worker reads the news: a meeting is over     it goes on from where it stopped the last time    reading/reader-places.sql
2  a run is queued                                  asked twice for the same meeting, it is one run   runs.sql
3  the Worker takes the run, for an hour at most    nobody else has it meanwhile                      runs.sql
4  it fetches the text of the meeting, and dies     that this step is done is written down            runs.sql
5  the hour is over, another Worker takes the run   it goes on with the next step                     runs.sql
6  it writes the summary: done                      once, and as Anna                                 runs.sql
```

A run whose **Worker** died five times ends as failed. Anna sees it under what waits, and lets it run again or puts it aside.

## An agent does a job

Anna presses «Write the letter to Boris», and an agent writes it. The agent acts in Anna's name, so three things must hold:

- **Anna wanted it.** A job is two **Nodes**: in one the agent writes how it goes, in the other stands what Anna asked for, and that one nobody changes afterwards. The database itself notes that the press was Anna's, and that is the yes, to this one **Node**. If Boris changes the job, or anybody, the agent too, has it name another **Node** of what was asked for, the yes is over, and the agent has the job no longer. An **Automation** that asked by Anna's **Grant** makes the job in several writes: they are no other's while that **Grant** lives.
- **One agent has it.** Each of its calls says that it is alive, and one that waits says it by itself. When it is silent for too long the job is free, and the next one goes on where it stopped. A new chat of the same person, by whichever program they let in, takes it over from their older chat at once, for it is they who say so; the older one hears `taken`. The key of a job is never taken over like that.
- **What it read goes to nobody else.** To write the letter it read Anna's private notes. While it has the job it works in one **Group**, the one where the job stands: here Anna's own. It sees what stands where everybody in it has a **Right**, and writes what nobody else sees. [rules.sql](../access/rules.sql) says so, for all that works by itself.

  The run of an **Automation** works in one **Group** too. By a **Grant** it is the one that person has for themselves. Else it is the narrower of two: where the **Node** stands that began the run, and where the **Automation** lies, if its **Package** put it into a **Group**. So one of «all» that a **Node** in Sales begins works in Sales; one that lies in the closed **Group** of its **Package** works there when a service begins it in «all», and finds again what it wrote there. When neither **Group** is inside the other it does not run, and its **Keeper** reads why. Without a **Node** it works where it lies, else where it is in force. It goes on standing where its **Package** is installed, so the **Keepers** there see it and switch it off.

## The files

Read these with care, they decide what an agent may do:

- [job-marks.sql](job-marks.sql): **whose job it is**: by whose hand each write was made, and whether the yes of whoever asked still stands.
- [sessions.sql](sessions.sql): **who has a job, and for how long**; how far it got, what it has cost, and how many go at once.
- [waiting-jobs.sql](waiting-jobs.sql): **which jobs an agent may take**.

Then the **Automations**:

- [runs.sql](runs.sql): **the runs**: what waits, who has it, how it ended.
- [outside-events.sql](outside-events.sql): **the events from outside that start them**: how long one stays.

And two that stand by themselves:

- [limits.sql](limits.sql): **how much anybody may use, and how much was used**: invitations of a day, jobs of a month.
- [owned.sql](owned.sql): **what belongs to something that ended**, found from the news.

What each **Setting** is: [`nodes/settings.sql`](../nodes/settings.sql).

## What always holds

**Runs**

- What is queued twice for the same change, event or hour runs once. One run has one holder, and a late word of one who lost it changes nothing.
- Runs about one thing go one after the other. An event goes before the clock, but the clock always gets its turn: a run of it that waited a minute goes next, on up to half of the threads.
- One **Group** does not fill the line for all: no more of its runs wait than `runs_waiting_group_most`, and while others wait too it has no more than half of the threads. What more it calls for is not lost: it is queued when some of these are done, and all others go on.
- A run is no **Node**: a million of them slow nothing. It goes after `runs_keep_days`. The newest of each **Automation** stays with it, and one that failed on an event waits for its **Keeper** up to `failed_runs_keep_days`, and the event with it.

**Jobs**

- Only a press of a person, or an **Automation** by a person's own **Grant**, asks for a job. What an agent or a program writes asks for nothing.
- A job that does not name what was asked for is nobody's to take, in a chat neither. A person's press that leaves it out is refused. An **Automation** makes a job in several writes, ties it first and names that **Node** last: by that write it asks.
- The yes is looked at when the job is taken, and at every call after that. Asked for again when it was over, a job begins from the beginning.
- A person gives a job to their own agent, or takes it back, by one press in the middle of it. Whoever had it has it no longer, at once, and hears so at the next call. The next one goes on from the place it got to, and what it has cost still counts.
- A yes covers what was asked for and nothing else: what the job may cost, which words go out and to whom, which model is asked. It stands in a **Node** that nobody changes, and a job that names another one has no yes, whoever wrote it. It is for one version of that **Node**: where a **Package** gave it a new form since, the job is asked for anew.
- Whoever does the job writes in its text. What it is about and what it follows was asked for too: an agent that ties the job to something else, or unties it, ends the yes. So does an agent of somebody else, who took the job in a chat, by its first word in it.
- **A job ends with the Account of whoever asked for it**, when that one ends or is being erased: nobody could take it any more. What was done already stays as it is. In both the row in `cursor` that names them goes.
- A job that ended waits for nobody, nor one whose **Node** of what was asked for ended. Brought back by the person whose yes it was, it goes on. Brought back by anybody else, it has no yes.
- What its person says in the middle, that the job may go on or that it may not, stands in the **Group** they have for themselves. This folder reads it, and no agent sees it. Said no, the key ends and nobody takes the job. It is said of what was asked for: asked for anew, it is asked of them anew. What they took back says nothing, and nor does what they said before it. Their own agent waits for their word as ours does.
- An agent in a chat works so only while it has the job. Finished, put down or lost, it does again what an agent does before its person's eyes.
- A job that somebody sees outside the **Group** where it stands waits for no agent: it could write nothing into it. So to ask for it is refused, and when it was shared afterwards its page says who is in the way.
- One that waits for another job, or for a meeting, sleeps and is alive. When what it follows is over it is woken once more, to finish.
- No more jobs ask a model at once than `jobs_at_once`, and of one person than `jobs_at_once_person`. An agent that pays for its own model is not counted.
- A **Package** can say of a **Kind** that it is decided and not written (`decided:<Kind>`), so that no agent changes what steers it.

**The rest**

- A limit is exact, however many use it at once. Past it nothing is counted and nothing is written.

## Doors

This is for whoever writes code that calls these functions. What holds for every folder, the codes too, stands in [core/sql](../README.md).

**Worker** in the second column: called by the API with `through` = `worker`; else `42501`. Where a table says `42501` about a **Node** or a **Group**, whoever sees it hears `VX004` instead.

### Runs

`core_claim_run` gives a `lease`, the number for having this run. Every word about the run brings it: `23514` when the run is over, or is no longer theirs.

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_queue_run(automation uuid, input jsonb, order_key text, result jsonb DEFAULT NULL) returns boolean` | Worker | False: this cause was queued before, and nothing is written. `input`: `{"cause": text, "slot"?: int, "event"?: int, "share"?: uuid, …}`. `share`: the **Node** on whose account it waits; without it only all together are counted. With `slot` the clock began it, and `core_due` knows of it by the same write. Those with one `order_key`, of which the first 80 letters count, go one after the other. `result`: it does not run, and this is how it ended; of `nothing to do` only the newest is kept | `22023` no `cause`. `VX001` the queue is full, `what` = `runs_waiting_most`; or too many wait on account of `share`, `runs_waiting_group_most` |
| `core_claim_run(seconds int) returns TABLE (run uuid, automation uuid, lease uuid, until timestamptz, input jsonb, queued timestamptz, tries int, step int, kept jsonb, began timestamptz)` | Worker | The next one. `step`, `kept`: how far another **Worker** got. `began`: when one first had it. No line: nothing waits | |
| `core_still_mine(run uuid, lease uuid) returns boolean` | API | Inside a write it also holds the run until the write is over. It asks nobody who they are: a **Step** writes for another **Account**, and the lease proves it | |
| `core_hold_runs(runs uuid[], leases uuid[], seconds int) returns int` | Worker | It has these for so many seconds more. How many it had: not one whose time was over, nor one that is being written in | |
| `core_reached(run uuid, lease uuid, step int, kept jsonb) returns boolean` | Worker | A **Step** is done. False: `kept` is larger than `run_kept_bytes`, and nothing is kept | `23514` |
| `core_finish_run(run uuid, lease uuid, result jsonb) returns void` | Worker | `result`: `{"state", "why"?, "step"?, "wrote"?}`; `state`: `done`, `nothing to do`, `refused`, `failed`. One that failed or was refused keeps how far it got | `23514` |
| `core_try_later(run uuid, lease uuid, until timestamptz) returns void` | Worker | It waits until then, and goes on after its last **Step** | `23514` |
| `core_give_back(run uuid, lease uuid) returns boolean` | Worker | It waits again, and this was no try; the first time it did not begin either. False: it was no longer theirs | |
| `core_last_runs(automation uuid, most int) returns TABLE (run uuid, state text, why text, step int, queued timestamptz, began timestamptz, ended timestamptz, wrote int)` | API | The newest first, and no text of anybody. `state` is one of the four above, `waiting`, `going` or `aside` | `42501` neither a **Keeper** of its **Group** or of «all», nor the **Worker** |
| `core_what_stopped() returns TABLE (automation uuid, name text, package text, "group" uuid, state text, run uuid, ended timestamptz)` | API | The **Automations** that do nothing until a **Keeper** says so, of those the caller sees, in the **Groups** they keep: `failed` or `refused`, the newest run ended so and was not put aside; `off`, this **Group** switched it off | |
| `core_run_again(run uuid, aside boolean DEFAULT false) returns text` | API | `waiting`: it goes on after its last **Step**. Or `aside` | `42501` not a **Keeper** of its **Group** or of «all». `23514` it neither failed nor was refused, or this was done already |
| `core_erase_runs(us uuid[], since timestamptz DEFAULT NULL) returns void` | inside | These **Nodes** go for good: what is queued about one goes, what kept the id of one ends as failed, `erased`, and what a **Worker** has at this moment it loses. `since`: only what was queued since goes, and no more | |
| `core_named_in_runs() returns uuid[]` | inside | The **Nodes** that any run names | |

### What follows from the news, and events

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_follow_ends(most int) returns int` | inside | Ends what belonged to what ended, or brings it back. As many as `most`: there is more | |
| `core_end_runs(most int)`, `core_end_events(most int) returns int` | inside | Takes out runs, or events from outside, whose days are over; an event not while a run still needs it | |
| `core_run_keeps_event(r run, ago interval DEFAULT '0') returns boolean` | inside | Does this run still need the event that began it. One that failed does no longer once its days are over, `ago` or longer | |
| `core_event_held(event bigint) returns boolean` | inside | Does any run need this event. `event`: the id of its **Fact** | |
| `core_run_outlived(r run, ago interval DEFAULT '0')`, `core_event_outlived(f fact, ago interval DEFAULT '0') returns boolean` | inside | Are its days over, `ago` or longer, and does nothing need it. The two above end these, and [health](../health/README.md) tells of one a day late | |

### Limits

`what` is the key of a **Setting**, and its value is the limit; without a value it is counted and never refused. A key that ends in `_day` is counted by the day (UTC), any other for good.

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_spend(what text, how_much bigint) returns void` | API | Counts it for the caller. A program counts for its person too, and so does its job. What an Automation or the **Brain** itself does is not counted | `VX001` past the limit, DETAIL `{"what", "until"}`. `22023` no such **Setting** |
| `core_used(node uuid DEFAULT NULL) returns TABLE (what text, most bigint, used bigint, until timestamptz)` | API | What was counted for this **Account**, or for oneself. `until`: when it begins at nought again; NULL: never | `42501` neither oneself, nor a **Keeper** of its **Group** or of «all» |
| `core_end_counts(most int) returns int` | inside | Takes out the counts of days that are over for longer than `usage_keep_days` | |

### Jobs

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_waiting_jobs(kinds jsonb, one uuid DEFAULT NULL, most int DEFAULT 1) returns TABLE (node uuid, rev int, title text, account uuid, by_grant uuid, asked bigint, asked_at timestamptz)` | API | What the caller may take, asked for first comes first; `account`: for whom. `kinds`: `[{"kind", "title", "needs"?: [{field: true or [value]}], "beforehand"?: {"kind", "needs"}}]`, what **Packages** declare as work. `title` and `needs` name fields of what was asked for. Each part of `needs` stands whole there, if a person pressed for it, or, where nothing of it stands there, whole on a **Node** of their own of that **Kind**. A list says which values count: the models that are offered. A job for which nobody would pay is not named, nor one that needs the word of its person first, for it would be refused. `one`: about this **Node** only, and then also when somebody has it or it is over | `42501` neither `agent` nor `program` |
| `core_why_waits(job uuid) returns text` | API | Why this job waits and nobody takes it: its person has not said yes to it, nobody asks for it as it stands now, or who sees it outside its **Group**, by name as far as the caller sees them. NULL: nothing is in the way, it is no job, or the caller does not see it | |
| `core_new_session() returns uuid` | API | A session. The oldest past `sessions_most` go | `VX007` no caller |
| `core_session_of(session uuid) returns TABLE (open uuid, job uuid, job_rev int, until timestamptz)` | API | What is open, and the job with the end of its key, as both are at this moment. It is asked at every call, so every call is a sign of life. `job` NULL: none, or it has it no longer. No line: no session of the caller's | |
| `core_open_in(session uuid, node uuid) returns boolean` | API | Opens a **Node**; NULL: nothing is open. False: no session of the caller's | `42501` the caller does not see it |
| `core_take_job(session uuid, node uuid, rev int, terms jsonb) returns TABLE (until timestamptz, place text, micro_usd bigint)` | API | Until when the session has it, how far the one before got, and what its model has cost since it was last over, in millionths of a dollar. A **Tool** that takes a job calls this before it writes on that **Node**. No line: no session of the caller's | `42501` the caller may not change it, asked once they have it: from then on they work in its **Group**. `23514` with DETAIL `over`: it is over, or longer at work than it may be; without: it does not say what is asked for, they did not ask for it, their word is needed first or they said no, what it follows is not there for them, or the **Node** of the session's last job is gone, begin a new session. `40001` with constraint `node_rev`: it was changed since `rev`. `55P03` with DETAIL `taken`. `VX001` as many are at work as may be |
| `core_job_said(job uuid) returns jsonb` | API | What the caller's person said last of what was asked for with this job: the whole text of that **Node**. NULL: nothing | |
| `core_still_at_it(session uuid, place text DEFAULT NULL) returns timestamptz` | API | A sign of life, and how long the key lasts now. `place`: how far it got, at most 200 characters; NULL: no further than before, as a sleeping agent says it. Gives NULL: no session of the caller's | `23514` with DETAIL `over`, `55P03` with DETAIL `taken`: it has the job no longer. `22023` `place` is too long |
| `core_ask_model(session uuid, answered boolean DEFAULT false) returns boolean` | API | Asked before each question to a model, and once more, with `answered`, when the answer is there. True: ask. From then until a minute after the answer the job counts among those at work. False: wait | `23514`, `55P03` as above |
| `core_add_cost(job uuid, micro_usd bigint) returns void` | Worker | An answer of its model cost so much, in millionths of a dollar: added up with the job, also when whoever asked has it no longer | |
| `core_job_holder(node uuid) returns uuid` | API | Who has this job now: the program that took it, or else the **Account** it is done for. NULL: nobody, or the caller does not see it | |
| `core_leave_job(session uuid) returns boolean` | API | Done or given up: the key ends in the same write, and the place stays for the next one. False: no session of the caller's | |
| `core_end_sessions(most int)`, `core_end_jobs(most int) returns int` | inside | Takes out sessions nobody used for a long time, or what was kept of jobs that nobody needs any more | |
| `core_is_as_asked(asked jsonb) returns boolean` | inside | Is the **Node** of what was asked for still there, in the version the yes was given for. `asked`: as it stands with the job in `cursor` | |
| `core_job_needed(job cursor) returns boolean` | inside | Is a job still needed, however old: it waits with a yes, a session has it or had it, or another job follows it. `job`: its row in `cursor` | |

`terms`: `{"asked"?: number, "ends": stage, "grant"?, "program"?, "follows"?: id, "last_stage"?: stage, "paid"?: bool}`

- `asked` is the number that `core_waiting_jobs` gave. It is left out in a chat alone, which may take what nobody asked for.
- A stage is `{"field": text, "values": [text]}`. `ends` is on the job itself: whoever writes such a value there ends the key at once. `last_stage` is on what it follows, or on the **Node** it names besides, `"node"`.
- `paid`: the **Brain** asks the person's own model for it.

