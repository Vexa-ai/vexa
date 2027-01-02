# nodes

How anything is written into the **Brain**: who writes, under which name, and what every write leaves behind.

- **Concern:** to make every write leave behind who made it, and what was there before.
- **Without it:** a text could be lost by a change, a request sent twice would be done twice, and nobody would know who wrote what.
- **With the others:** it writes into [tables](../tables/README.md). Who may do what is in [access](../access/README.md): it asks there who keeps a **Group** and who sees a **Node**, and `access` asks here who is asking and which **Setting** holds.
  How a **Node** ends, and comes back, is in [life](../life/README.md). Every folder that writes, and the API, asks it.
- **Tried alone:** not quite: `access` is loaded with it, for the two lean on each other. Nothing that comes after them is there, and nothing stands in for anybody. How: [tests](tests/README.md).

## One write, from start to end

Anna gives a task a new name. This is what happens, and which file does it:

```
1  who is it?             Anna, in the browser                                  caller.sql
2  was it done already?   no, this request is new                               answers.sql
3  may Anna?              yes                                                   the folder access
4  the text is changed    unless somebody changed it since Anna opened it       the folder access
5  a Fact is written      «Anna, now; before that it was: write to Boris»       facts.sql
6  the answer is kept     sent once more, it gets this answer, not a new write  answers.sql
```

All of it is one write: either all six happened, or nothing did.

## The files

Read these two with care:

- [caller.sql](caller.sql): **who is asking**. The API finds out who came and says it once; the database holds to it until the write is over. There are sixteen ways to come, a line each: a person in the browser, a program, the job of an agent, an **Automation**.
- [facts.sql](facts.sql): **what a write leaves**. The database adds a **Fact** at every write, by itself, so no code can forget it.

The others are short to understand:

- [names.sql](names.sql): **a Node can have a name**, for example the address of a page or the number of a letter. Asked for twice under one name, it is made once. Of a **Node** that one does not see, its name tells nothing: it is free to them.
- [ids.sql](ids.sql): **how a Node gets its id**. The **Brain** makes it, and nobody can choose one: whoever could, could take the place of a person who has not come yet. Here too: how the text of a **Node** is read.
- [inside.sql](inside.sql): **what lies in which Collection, at any depth**. A letter is in «Offers», «Offers» is in «Sales»: so the letter is in «Sales» too, and that is written down at once. Who is in which **Group** is no matter of this file: [access](../access/README.md) says it. Its last function keeps two writes from spoiling this for each other. It is the hardest place of the folder.
- [answers.sql](answers.sql): **one write is done once**, also when the line breaks and it is sent again.
- [settings.sql](settings.sql): **everything that can be set**, in one list: how long things are kept, how much one may do.
- [marks.sql](marks.sql): **what one write notes for itself**, for example «this is an erase». The notes go when the write is over.

## What always holds

- Every new, changed or ended **Node** and link leaves a **Fact**. The database writes it, never the application.
- Whoever holds an older text is refused when they save. So nobody writes over another's change without knowing.
- Nobody is asked here whether they may: that is decided in `access/` alone.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

What holds for every folder, the codes too, stands in [core/sql](../README.md).

### Who is asking

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_act_as(account uuid, through text, at_group uuid DEFAULT NULL, until timestamptz DEFAULT NULL, fresh boolean DEFAULT false, only_look boolean DEFAULT false, session uuid DEFAULT NULL, automation jsonb DEFAULT NULL, tool uuid DEFAULT NULL, program uuid DEFAULT NULL, acts_for uuid DEFAULT NULL, by_grant uuid DEFAULT NULL, site uuid DEFAULT NULL) returns void` | API | Said once, first of all in a transaction, and gone with it | `22023` a word or a combination that is not in the tables below. `23514` said a second time. `VX007` who acts can act no more, below |
| `core_acting() returns core_acting` | inside | One row, all that was said, under the same names and of the same types: `account, through, at_group, until, fresh, only_look, session, automation, tool, program, acts_for, by_grant, site`. `account` is who signs at this moment, NULL when nobody can | `VX007` nothing was said |
| `core_said() returns core_acting` | inside | The same row as it was said: `account` is who came, also while the **Brain** writes in another's name. Every field NULL when nothing was said | |
| `core_caller() returns uuid` | API | The **Account** that signs what is written now | `VX007` nothing was said, or nobody is there: `nobody`, `agent` |
| `core_write_as(account uuid) returns uuid` | inside | From here on this **Account** signs, and `fresh` is false. Gives back who signed before; whoever calls it puts that back before it returns | `VX007` no **Account**, or nobody signed before |
| `core_all_group() returns uuid` | inside | The **Group** «all»: `00000000-0000-0000-0000-000000000001`. IMMUTABLE | |
| `core_worker_account() returns uuid` | inside | The Brain's own **Account**: `…000000000002`. IMMUTABLE | |
| `core_broker_account() returns uuid` | inside | The **Account** that goes to outside services: `…000000000003`. IMMUTABLE | |

What `through` may be:

| `through` | Who comes so | `account` | What it may at most |
|---|---|---|---|
| `browser` | a person with a login | the person | all that is theirs |
| `confirm` | a person on the confirm page | the person | the same |
| `machine` | a key made on the machine | whose key it is | the same, but what asks for `fresh` |
| `program` | a program its person let in | the program's own **Account** | what both the person and the program may |
| `job` | the key of one job | the person it is done for | what the person may, and no more than the program when it is one. Without a `session`, or with one that never had a job: begin it, read the job and take it, nothing else |
| `automation` | a run | who the **Automation** acts as | what that **Account** may |
| `connection` | the **Broker** | `core_broker_account()` | what the person let it do by this **Grant**; without one, look at what the **Broker** itself has a **Right** on, and write down there what a service sent: the **Fact** `broker:<name>` and nothing else |
| `worker` | the Brain's own work | `core_worker_account()` | what a door says the **Worker** may |
| `signin` | the API, before it is known who came | `core_worker_account()` | what a door says the API may |
| `nobody` | nobody signed in, and nobody will | must be NULL | nothing |
| `site` | a guest of a **Site** | their **Account**, or the **Node** of a link | look at what is in that **Site** |
| `installer` | the key of an installer | who said yes to it | look, for the difference an install would make |
| `asks` | the API, for a key that only looks and asks for its person's yes | the person | make one **Node** `Waiting` under the name `yes:<request>` in their own names, and nothing else |
| `tries` | the API, for the look before an install | the person | write what the install would. Nothing of it is ever kept |
| `agent` | the key the Brain's own agent waits with | must be NULL | look at what waits |
| `erase` | the Brain, on the day of an erase | the person | erase themselves |

`worker` and `signin` are one **Account** and not one thing: whoever lets the **Worker** do something asks for `through`, never for the **Account**. What each may do is decided in [`access/`](../access/README.md); here it is only said.

What is said beside each, and what is refused there, stands in one line for each in `core_ways`.

- `asks` and not `installer`: an `installer` can write nothing at all, by PostgreSQL itself, so no mistake elsewhere lets it. What it asks for the API writes in a transaction of its own, under this word.
- **`tries`** may write, for an install that is only compared is not proven. When the transaction closes the database itself refuses to keep it (`25006`), and nothing can take that back. So whoever tries reads the answer and rolls back.
- **`only_look`**: PostgreSQL itself refuses every write until the transaction is over, in every table and inside every function (`25006`), and nothing can take that back. «always»: so it is, whatever was said. A job cannot have it: what a job has read is noted, and that is a write.
- `until`: when the login or the key ends. A job has none here: its end stands with its session, and is looked up there.
- `tool`: the **Tool** that does this. A **Kind** may name the only **Tools** that write it.
- `automation` is the cause of a write: `{"automation": id, "rev": int, "item": id of the run, "depth": int from 1, "chain"?: …, "event"?: …}`, as the [contract of a Fact](../../../shared/contracts/fact/README.md) has it.

`VX007`, always in the same words, when one of these holds:

- `by_grant` is no **Grant** of the person acted for, or has ended, or the program is not theirs: the `owner` of a program's **Account** is its person;
- `account`, `acts_for` or `program` is not there or has ended. An erase begins by ending the **Account**, so from then on only `erase` passes, until it is done;
- `until` is past;
- a `job` with a `session`: that session is not this **Account**'s, had a job and has none any more, or its `job_until` is past. One that never had a job passes: it is only beginning.

A `job` whose `program` or `by_grant` are not those it was taken with is `22023`.

The database believes what the API says here: it is the API that found out who came.

### Ids and names

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_new_id() returns uuid` | API | A new id, in the order of time | |
| `core_id_of_key(owner uuid, key text) returns uuid` | API | The id that follows from a name. `owner`: the **Account** or the **Group** whose name it is. It reads nothing, so it does not say that there is such a **Node**; and one that somebody named in a **Group** has another id. Whoever looks for a **Node** asks by its name. IMMUTABLE | `22023` a key that is not 1 to 200 characters |
| `core_id_of_text(said text) returns uuid` | inside | A text as an id. NULL: it is none | |
| `core_node_at(key text, within uuid DEFAULT NULL) returns uuid` | inside | The **Node** under this name in the names of `within`, the caller's own when NULL; a second name counts too. Of several the oldest. NULL: there is none. **It does not ask whether the caller sees it**: it is for the names that are the **Brain**'s own | as `core_id_of_key` |
| `core_seen_at(key text, place uuid) returns uuid` | inside | The same of those the caller sees, for every other name. NULL: there is none that they see | as `core_id_of_key` |
| `core_lock_name(key text, place uuid) returns void` | inside | Whoever gives this name there meanwhile waits until this write is over | |
| `core_id_at(key text, within uuid) returns uuid` | inside | The id under this name of the **Brain**'s own, whether the **Node** is there or not | as `core_id_of_key` |
| `core_make_at(key text, body text, within uuid DEFAULT NULL, beside uuid DEFAULT NULL) returns TABLE (id uuid, rev int, created boolean)` | API | Makes a **Node** under a name, one row. `created` false: one that the caller sees was there, and nothing was written. One that they do not see is not told of, and theirs comes beside it; `rev` is then the one of now, and an ended one is still there. With `key` NULL: a **Node** under a new id, and `within` is the **Group** where it stands. `beside`: the **Group** of the **Collections** it is put into by the same write, as `core_group_of_collections` gives it | as `core_id_of_key`; a name that is the **Brain**'s own. `23514` `beside` is another **Group** than `within`. And whatever the guards of `node` refuse |
| `core_make_named(key text, body text, within uuid DEFAULT NULL, beside uuid DEFAULT NULL) returns TABLE (id uuid, rev int, created boolean)` | inside | The same under a name of the **Brain**'s own | as `core_make_at`, but for the names of the Brain; and `22023` `within` without a `key` |
| `core_make_in(key text, body text, at_group uuid, closed boolean DEFAULT false) returns TABLE (id uuid, created boolean)` | inside | Makes a **Node** under a name of this **Group**, and it stands there. `closed`: a **Group** that is closed. One that is there already under the id that follows from the name is given back, and nothing is written | |
| `core_make_as(id uuid, body text, key text, within uuid, at_group uuid DEFAULT NULL, closed boolean DEFAULT false) returns TABLE (rev int, created boolean)` | inside | Makes the **Node** with this id, as the others here do: under the name `key` of `within`, of who signs when NULL, and it stands in `at_group`. One that is there already stays as it is | whatever the guards of `node` refuse |
| `core_is_brains_name(key text) returns boolean` | inside | Is this a name by which the **Brain** finds what it made itself: `setup:`, `release:`, `box:`, `account-group:`, `connected-group:`, `tried-group:`. Nobody else gives one | |
| `core_is_kind_name(name text) returns boolean` | inside | Is this a name that a **Kind** may have | |
| `core_make_account(key text, body text) returns TABLE (id uuid, created boolean)` | inside | Makes an **Account**: a **Node** that is its own and wrote itself. `key` is a name among those of `core_worker_account()`, the same for the same person at every sign-in; NULL: a new id, for a **Group**, a program, or an address nobody has proved yet. **It does not ask who calls** | as `core_id_of_key` |
| `core_name_made(node uuid) returns TABLE (key text, within uuid)` | inside | For a trigger of `node`: under which name this one is being made, said together with its id. No row: under none. `within` NULL: among the names of who signs | |
| `core_is_node(node uuid) returns boolean` | inside | Is there such a **Node**, ended or not, whoever asks | |
| `core_json(body text) returns jsonb` | API | The text as JSON. NULL when it is no JSON object. IMMUTABLE | |

`core_make_at` always tries to write, so the guard of `node` (`c_`) is asked first. `within` another's **Account**, or a **Group** the caller may not make things in: the guard refuses, and in the
same words whether something is there or not. A **Node** made within a **Group** stands in that **Group**; else in `beside`; with neither in the one its person has for themselves. Two different ones are refused.

### What a write leaves

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_add_fact(node uuid, op text, more jsonb DEFAULT '{}') returns bigint` | inside | A **Fact** in the Brain's own name (source `core`), signed by who acts, and its id. The one way to write one: its body is `{"op": op}` and what `more` has. A NULL in `more` is left out | |
| `core_mark(what text, node uuid DEFAULT NULL) returns void` | inside | A note until the end of this write. The same twice is one | `23514` a word not in the list: `erase`, `sweep`, `holders`, `tried` |
| `core_marked(what text, node uuid DEFAULT NULL) returns boolean` | inside | Was it noted in this write; with NULL, about any **Node** | |
| `core_unmark(what text) returns void` | inside | Takes the note back before the write is over: what it let through is let through no longer | |
| `core_begin_by_itself() returns boolean`, `core_end_by_itself(began boolean) returns void` | inside | What the **Brain** does by itself. Between the two the guards ask nobody, and only what nobody may do stays refused. Always the pair, in one function: the first gives whether this call began it, and the second is given that | |

What it is called with. A `?` may be left out:

| `op` | `more` | Whose |
|---|---|---|
| `node.end`, `node.unend` | `reason`, `because`?: the id of the **Fact** that decided it; `undoes`?, only for `node.unend`: the id of the end | life |
| `key.alias` | `key`, `within`? | access |
| `consent.used` | `consent`: the id of the **Fact** that said yes. Once for each | access |
| `consent.refused` | `consent`: the same id. The person said no to it | access |
| `group.close`, `group.open`: who is around a **Group** has no **Right** in it from then on, or has it here too | | access |
| `group.nobody_kept_it`: the move brought this **Group** so | | the move, [core/move](../../move/README.md) |
| `mark.passes`, `mark.reaches` | `kind`: `mark`; `mark`: the **Node** that stays inside; `quiet`. Whether that mark reaches this one, as it was judged when it was filed there or the mark put on | access |
| `erase.asked` | `until` | erase |
| `erase.taken_back`, `erase.stopped`, `erase.opened`, and on each **Group** that goes with them `erase.emptied` | | erase |
| `erase.begun`, `erase.done` | `nodes`: how many went. While it is under way also how far it is | erase |
| `erase.removed`: an erase took **Facts** out of this **Node** | | erase |

The database writes these **Facts** by itself, all with source `core`; nobody calls anything for them:

| When | Body |
|---|---|
| a **Node** is made | `{"op": "node.create", "rev": 1, "key"?, "within"?}`, the last two when it was made under a name |
| its text is changed | `{"op": "node.edit", "rev": n}`, and the text before in `fact.before` |
| a link is made, gets another end, is taken back | `{"op": "link.add" \| "link.until" \| "link.remove", "lid", "kind", "side": "src" \| "dst", "until"?}`: two **Facts**, one on each **Node**. They say one `lid` and never the other **Node**. `"quiet": true` on that of `dst`: a **Package** named the link or its kind is 6, and whoever wrote it may not change that **Node**. Nobody is told of it ([access](../access/README.md)) |
| a **Right**'s time is over | whoever turns `link.told` to true gets both halves written: `link.until` with `"lapsed": true` |

Every **Fact** written by an **Automation** or at a job gets `"cause"` in its body, at a job `{"session": id}`; [`work/`](../work/README.md) adds which job, while there is one. The news of a **Fact** is a row of `change`, written with it; a quiet one is no news, but of a **Right**: that has its number, and is told only to whoever had it.
`inside` is kept true at every link by `core_update_inside()`, a trigger: whoever writes a link of kind 5 finds it right in the next statement. A ring is refused with `23514`.

### One write is done once

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_answer_of(request text) returns jsonb` | API | `{"ops": hash, "answer": […]}` of the caller's own write under this number, or NULL | `VX007` nobody signs |
| `core_save_answer(request text, ops text, answer jsonb) returns void` | API | Remembers it; the last statement of the write. `request`: 8 to 128 of `A-Za-z0-9._:-`; `ops`: the sha256 of what was asked, 64 hex; `answer`: a list | `23505` the same write is done already, by a twin: take `core_answer_of` |
| `core_end_answers(most int) returns int` | inside | Takes out those past the **Setting** `answers_keep_days` | |

### Settings

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_setting(key text, at uuid DEFAULT NULL) returns jsonb` | inside | The value that holds for `at`, a **Group** or an **Account**, or for whom any other **Node** is of; NULL: for the whole Brain. Of a limit the lowest on the way out; of any other its own, else that of the nearest **Group** upwards, else that of «all». While nobody set one for «all», the usual one stands there. A value that does not fit its form is passed over for the one set before it | `22023` `at` knows no such **Setting**: never NULL and never «no limit» |
| `core_number(key text, at uuid DEFAULT NULL) returns bigint` | inside | The same for a **Setting** that is a number: the one way to read it. NULL: no limit | as `core_setting` |
| `core_kept_since(key text) returns timestamptz` | inside | What is older has had its days. `key`: a **Setting** that says how many days | as `core_setting` |
| `core_settings(at uuid DEFAULT NULL, only_key text DEFAULT NULL) returns TABLE (key text, value jsonb, usual jsonb, type text, least bigint, most bigint, says text, own_value boolean, is_limit boolean, risks text, set_at uuid, set_by uuid, set_when timestamptz)` | inside | All that `at` knows, by key: the Brain's own, and those of the **Packages** installed there or above. `value` is what `core_setting` gives; `own_value`: a **Group** may have its own; `risks`: what a change may do; `set_at`, `set_by`, `set_when`: on which **Node** it was set, by whom and when, NULL when the usual one holds | |
| `core_setting_of(key text, at uuid) returns core_setting_form` | inside | What this **Setting** is, one of the Brain's own or of a **Package** that `at` knows: its type, its usual value, the least and the most | `22023` no such one |
| `core_setting_said(key text, said jsonb, own boolean DEFAULT false) returns core_setting_form` | inside | A **Setting** as a **Package** says it. `own`: a **Group** may have its own, whatever the **Package** says | |
| `core_settings_brought(at uuid, only_key text DEFAULT NULL) returns SETOF core_setting_form` | inside | Those of the **Packages** installed at `at` or above it, all or the one with this key; no row: there is none | |
| `core_setting_fits(form core_setting_form, v jsonb) returns boolean` | inside | Is this a value of such a **Setting** | |
| `core_setting_on(form core_setting_form, on_node uuid, whom uuid DEFAULT NULL) returns fact` | inside | The **Fact** that says it last on this very **Node**, for `whom` or for all there; no row: nobody said it there | |
| `core_setting_may_stand(form core_setting_form, value jsonb, on_node uuid, whom uuid DEFAULT NULL) returns void` | inside | Nothing, when this value may stand there. SQL NULL: it is to be taken back | `22023` a value that does not fit, an own value where none may be; for `whom`, what is no limit for that one, or a **Group** they are not in |
| `core_set_setting(key text, value jsonb, at uuid DEFAULT NULL, whom uuid DEFAULT NULL) returns void` | API | Sets it: a **Fact** with source `setting`, body `{"op": "setting", "key", "value", "for"?}`, on `at`, or on «all». SQL NULL: `at` has none of its own any more. `whom`: a limit for this **Account** or **Group** alone, the word `for`. The same value again writes nothing | `22023` no such **Setting**, and as `core_setting_may_stand`. `42501` by the guard in access, which asks who it is |

`core_setting` and `core_settings` ask nobody who they are, so the API has no right to them: it reads them by `core_settings_seen` of [`access/`](../access/README.md).

The Brain's own **Settings** stand in one list, `core_setting_list` in [`settings.sql`](settings.sql): key, type, usual value, bounds, whether a **Group** may have its own, whether it is a limit, what a change risks, what it means. No other page repeats a value from it.
A limit says how much there may be at the most. It stands in a **Group**, and holds for all in it, or for the one **Account** or **Group** in it that `for` names. Whoever keeps the **Group** where it stands
sets it. Of several on the way out the lowest counts: so nobody inside goes past what is set outside, and what «all» sets for a **Group** is one line, what that **Group** sets for itself another. What is
counted for an **Account** wherever it works is limited in «all»: a **Group** somebody is in does not limit what they do elsewhere.

What a change **risks** is one word in that list. The page where a person says yes tells it, and an agent asks its person first for all but `none`:

| Word | A change may |
|---|---|
| `money` | cost money |
| `opens` | open something to others: who comes in, or what goes out to them |
| `wall` | make weaker what protects the **Brain** |
| `deletes` | let what is kept go sooner, and for good |
| `none` | do none of these |

| Type | Values |
|---|---|
| `yes-no` | true, false |
| `number` | whole, from 0, or between `least` and `most` |
| `days` | whole, from 1 to 9999. Never null: nothing stays for ever because nobody set an end |
| `id` | of a **Node**, or null |
| `text` | at most 200 characters |
| `hosts`, `addresses` | a list of at most 100 host names; of at most 1000 email addresses |
| `returns` | a list of at most 50 whole addresses, `https://…/…` or with the scheme of a program of its own; without `#` and `*` |
| `names` | a list of at most 16 `{"id": a word, "name": what people read}` |
| `models` | a list of at most 16 `{"id", "name", "says", "window", "answer", "effort", "prices": [{"in", "out", "over"?}], "search"}`: what each means stands above `core_is_model` |

A `number` with no usual value takes null besides: a limit is then counted and nobody is refused.

One of a **Package** is a **Node** it brings, `{"kind": "Setting", "key", "type", "usual", "risks", "says", "least"?, "most"?, "own_value"?}`, and goes with it. It is asked for as `<package>.<key>` in
small letters, `meetings.ready_before`, and known at the **Group** where the **Package** is installed and in those below; of two **Packages** of one name the nearest counts. Brought at a **Group**, it can be
set there and in every **Group** below; brought at «all», only for the whole **Brain**, unless it says `own_value`. Its type is `yes-no`, `number`, `text`, `hosts` or `addresses`, and it is never a limit.

### What create gives

`core_fact_of_node()`, a trigger, `core_fact_of_link()`, a trigger, and `core_add_fact(uuid, text, jsonb)` belong to the user `core_facts`, and `core_owner` may call the last: these three write **Facts** of the source `core`, and nobody else can.
