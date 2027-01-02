# packages

What a **Package** adds to the **Brain**, for whom it holds, and what becomes of what people wrote with it.

- **Concern:** what holds for a **Group** because of a **Package**.
- **Without it:** the **Brain** would know only its own **Kinds**: no meeting, no deal, and no **Automation**.
- **With the others:** it writes through [nodes](../nodes/README.md), ends through [life](../life/README.md), and asks [access](../access/README.md) who may. The database itself asks it at each write whether the **Node** fits its **Kind**. The upkeep in
  [work](../work/README.md) has it go on with old **Nodes**, and the API asks it what is in force.
- **Tried alone:** by stories with made-up **Packages** ([tests](tests/README.md)), on a new database that holds `core/sql` up to this folder. What comes before it is real: nothing stands in.

## Anna installs Notes for Acme

A **Package** brings **Nodes**, not code: sorts of things that can be written, pages, **Tools**, **Automations**. Notes brings one sort of thing, the **Kind** Memo, with one field, `line`.
Anna keeps the **Group** Acme:

```
1  what would change?            a new Kind, Memo. All of Acme may see it                      install/
2  Anna says yes                 to just that. If it is another by now, Anna is asked anew     install/
3  it is written                 all of it or nothing, in the name of Acme                     install/
4  it holds                      in Acme and every Group in it, and nowhere else               in-force.sql
5  Boris of Acme writes a Memo   with a `line` it is taken; with a `colour` it is refused      kinds.sql
```

All that Notes brought is filed in one **Node**, its **Setup**, and stands in Acme. When Anna leaves, Notes stays, for it belongs to Acme. Installed at «all», it holds for everybody.

What Notes brought nobody changes by hand, not even Anna: it changes with its next version.

## The next version calls the field `words`

Boris has written forty Memos, each with a `line`. None may be lost, so the new version says itself how an old Memo becomes a new one: `"turn": {"rename": {"line": "words"}}`.

- From the install on, a new Memo has `words`.
- The **Worker** turns the forty, some at a time ([new-form.sql](new-form.sql)). Each is an ordinary change, so the text before stays.
- One that does not fit even then is left as it is, and a **Fact** on it says why. How many those are, and what they miss, Anna saw before saying yes.

## Notes is taken away

Anna sees how many Memos there are and decides: they stay and are only read, they move to a **Kind** of another **Package** that takes them, or they go after some days. The **Worker** does it
([left-behind.sql](left-behind.sql)). «Go» ends what is Acme's own, and never what somebody wrote only for themselves. The **Setup** ends and is kept, so Notes can come back in the same **Nodes**.

## The files

Read these with care:

- [kinds.sql](kinds.sql): **what a Node of a Kind must look like**, asked at every write. Here too: a **Kind** that its own **Tools** alone write, for example an invoice that only «Make an invoice» writes.
- [in-force.sql](in-force.sql): **what holds for a Group**. The one place where this is asked.
- [automations.sql](automations.sql): **an Automation at a Group**. Is it on, as whom does it run, what sets it off, and why does it stand still.
- [install/](install/README.md): **the one road** for a new **Package**, its next version, an earlier one, and taking it away.

What becomes of what people wrote:

- [new-form.sql](new-form.sql): **a Kind has a new form**: old **Nodes** become new ones, some at a time, however many there are. The next two go through them in the same way.
- [left-behind.sql](left-behind.sql): **a Kind is gone**: what was decided about its **Nodes** is done.
- [terms.sql](terms.sql): **how long things stay**, where a **Kind** says so: the last five texts, or thirty days after the end. Where nothing is said: for ever.

The rest:

- [versions.sql](versions.sql): **earlier versions are kept**, so that one can go back.
- [declared.sql](declared.sql): **what a Package tells the core**, for example «everybody new gets a calendar».
- [accounts.sql](accounts.sql): **everybody new gets it**, and those who are here already.
- [own-collection.sql](own-collection.sql): **one Collection in a Package, and every Group has its own**: what Acme files there, no other **Group** sees.

## What always holds

- A **Package** belongs to its **Group**. The **Brain** itself signs all it brings, so it outlives whoever installed it.
- The core knows no **Package** by name, and a **Package** describes none of the core's own **Kinds**, such as `Group` or `Grant`. By those it is decided who gets in.
- What a **Package** brings stands in the **Group** it is installed at, and is seen by whoever sees there.
- A **Group** that a **Package** brings is closed, and nobody keeps or joins it. Its **Automations** have a **Right** there and nowhere else. For a person they work by their **Grant**.
- A **Connection** comes only at «all»: the **Broker** goes out through no other.
- What people write at a **Group** is read there and nowhere else, until somebody shares it.
- A **Kind** whose **Nodes** a **Tool** writes after a person's yes always names the **Tools** that write it. Else a program could write one without that yes.

## Doors

For whoever writes code that calls these; to understand the folder it is not needed. What holds for every folder, the codes too, stands in [core/sql](../README.md).

Who may not see a **Node** is answered as if it were not there: `42501`. Who sees a **Group** and is not its Keeper hears `VX004`. A **Group** is always named by its id, "all" too.

"The Brain's own work" is `through` = `worker` in `core_act_as`, never the **Account** alone. By a key that only looks nothing here writes.

### What a **Kind** says

```
{"kind": "Kind", "name": "Memo", "shape": "Kind/2", "fields": {"words": {}, "due": {"type": "string", "time": "day"}},     time: day, moment or any
 "mode":  "refuse",                          what does not fit is not written; without it all is written
 "turn":  {"rename": {"line": "words"}},     or "set": {field: value}, "drop": [field], "links": {L: {"to": [K]}}; or {"by": "Mend"}: the Package's own Automation does it
 "keep":  {"texts_last": 5, "ended_days": 30, "rests": {"field": "stage", "days": {"done": 14}}},      how long things stay: terms.sql
 "stays": true,                              what such a Node says is never changed, by nobody: who wants it otherwise makes another
 "takes": ["Draft"],                         whose Nodes it can take over
 "leave": "stay",                            what the Package advises for its Nodes when it goes: stay or go
 "written_by": ["SetBase"]}                  the Tools that alone write it, of the same Package; the refusal is 23514 and names them
```

All it may say stands in [kinds.sql](kinds.sql). An install refuses any other word as `miswritten`, and names it and its place: «the field line says shape».

### `kinds.sql`: what a **Node** of a **Kind** must look like

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_kind_for(node uuid, name text DEFAULT NULL, within uuid DEFAULT NULL) returns TABLE (…)` | API | A row for each description that holds for this **Node**: from each place it lies in, the nearest one upwards. `name`: the **Kind** it is about to have. `node` NULL: one the caller is about to make, filed in `within`. So it can be asked before a text is kept. No row: nobody declared that **Kind** | `22023` neither `node` nor `name` |
| `core_kind_named(name text) returns TABLE (…)` | API | The same rows for a **Kind** asked by its name: for everyone, and at the **Groups** the caller sees | |
| `core_kind_stays(called text, node uuid) returns boolean` | inside | Does what this **Node** of this **Kind** says stay as it was made: so says the **Kind** in any **Group** around it, and a nearer one of the same name does not loosen it. Whoever changes it is refused, `23514` | |

A row is `(kind uuid, at_group uuid, package uuid, refuses boolean, read_only boolean, fields text[], html text[], written_by text[], form jsonb)`. `kind` is the **Node** that describes it. `refuses` false:
what does not fit is written all the same. `read_only`: its **Package** was taken away or dropped it, so its **Nodes** are read and not written. `html`: the fields that say `"html": true`; the API looks through them before it keeps a text.
`written_by`: the **Tools** that alone write it, NULL when anybody may. A link that another **Package** has is none of theirs: it tells of the **Node**, as which job wrote it, and changes nothing of it. `form` is all the description says, as it was written.

A write that does not fit is refused with a word and a field: `field:F` not declared, `type:F`, `max:F` too long, `value:F` not one of those named, `required:F`, `move:F` a forbidden move, `reserved:F`.

### `new-form.sql`: **Nodes** of the old form become new ones

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_turn_next(most integer) returns integer` | inside | Goes through at most so many and turns those of the old form, and their links. How many it dealt with, those it left as they were too. As many as `most`: there is more | |

`"links": {"about": {"to": ["Company"]}}` in `turn`: links `about` that came here from a Company go out from here to it; `"from"` is the other way, and so the way back. Only what was written before a version first said so turns: whoever
writes after it writes the new way. Who made a link and when stays; is there one the new way already, that one stays. How many turned stands on the **Kind**, in its **Fact** `all turned`.

### `left-behind.sql`: **Nodes** of a **Kind** that went

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_carry_out(most integer) returns integer` | inside | Goes through at most so many and moves or ends them, as was decided. How many it dealt with, those it was refused on too. As many as `most`: there is more | |

### `in-force.sql`: what is in force for a **Group**

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_kinds_of_core() returns text[]` | inside | The **Brain**'s own **Kinds**, the list of [`kinds.json`](../../../shared/contracts/api/kinds.json). `tests/test_kinds.py` holds the two together | |
| `core_packages_at(here uuid) returns TABLE (package uuid, name text, version text, at_group uuid, since bigint, gone boolean)` | API | Its own first, then those from above, the nearest first. `gone`: it was taken away at this very **Group**, and `version` is its last one; those from above are only ever in force. No row for a **Group** the caller may not see | |
| `core_tools_for(caller uuid) returns TABLE (tool uuid, rev integer, body text, package uuid, package_name text, at_group uuid, since bigint, tool_by_keeper boolean, package_by_keeper boolean)` | API | The **Tools** of every **Package** that reaches the caller, only those they see | `42501` `caller` is not the one who asks |
| `core_connections() returns TABLE (connection uuid)` | API | The **Connections** that the **Packages** at "all" bring, only those the caller sees. By it the **Broker** knows through which it goes out | |
| `core_brought(nodes uuid[]) returns TABLE (node uuid, package uuid)` | API | Those of them that a **Package** brought and still holds. None of the others, so that a person's own can be told apart. The caller need not see the **Package** | |
| `core_moved(after bigint, upto bigint) returns boolean` | API | Whether a change in this stretch, `after` not in it, may have moved which **Tools**, **Automations** or **Kinds** are in force, or who gets them. When an end is NULL: true, look again | `42501` not the Brain's own work |

`since` is the place of the install in the order of all that is written.

`tool_by_keeper`: it is installed at "all", and its text is the one that was installed. `package_by_keeper`: it is installed at "all",
where only a Keeper of "all" installs. A **Package** that a **Group** installed is not trusted, whoever installed it there.

What a **Group** wants in order, the nearest first, is told here by the order of the rows; whoever only asks who is inside asks `core_groups_around` of access.

### `automations.sql`: an **Automation** at a **Group**

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_automations_at(about uuid DEFAULT NULL, one uuid DEFAULT NULL) returns TABLE (id uuid, rev integer, by uuid, at timestamptz, body text, at_group uuid, account uuid, scope uuid, why text, package_name text, lies_in uuid)` | API | Those in force; `about`: the **Node** that a run is about, as they are in the **Group** where it stands, those from around it too. Without one, at every **Group** and at "all". `one`: only this **Automation** | `42501` not the Brain's own work |
| `core_switch_automation(automation uuid, at_group uuid, runs boolean) returns void` | API | A Keeper switches an **Automation** on or off for their **Group**, one that comes from above too. The newest word counts, and stands on the **Group** as a **Fact** with the source `switch`. The same again writes nothing | `42501` no such **Automation** for the caller, or no Keeper. `22023` `runs` NULL |
| `core_automation_on(automation uuid, at_group uuid) returns boolean` | inside | Is it on there: unless a Keeper of this **Group** switched it off last | |
| `core_grants_for(automation uuid, nodes uuid[]) returns TABLE (node uuid, "grant" uuid, account uuid, connection text)` | API | Of these **Nodes** those that are one person's own, each with their living **Grant** to this **Automation**. By it the **Worker** knows for whom it begins | `42501` not the Brain's own work |

`why` is the reason an **Automation** does not run, NULL when it runs: this **Group** switched it off, **Automations** are off for the whole Brain, its **Account** was not made for it, or, where a
**Group** brought it, its **Account** may not get there. `account` is whose word counts for it, `scope` where it works: the **Group**'s own **Collection** where each has one.

### `versions.sql`: earlier versions

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_version_of(package text, version text, at_group uuid) returns jsonb` | API | That version as it was sent: `{name, version, uses, rules, source, files, nodes, group, gone}`. `version` NULL: the one in force, at this **Group** or the nearest above; when there is none, the last one that was here, with `gone` true. An earlier one by its number: only of this very **Group**. NULL: never installed. Of one that the move of an older Brain brought, only `{name, version, group, gone}`, until it is installed anew | `42501`, `VX004` not a Keeper of this **Group**. `23514`, constraint `not_kept`: only its head is left |
| `core_save_version(sent jsonb, at_group uuid) returns integer` | inside | Keeps the version that goes in, whole: `sent` is what the request says of this **Package**. How many older ones now keep only their head. How many stay whole is a **Setting** | |

A Keeper of a **Group** gets the version in force from above whole, its files too: whoever has a **Package** may read it. Earlier versions of what stands above are for the Keepers there.
`nodes` have names and marks and no ids, so the same version can be put in again: that is what `back_to` of an install does.

### `own-collection.sql`: a **Collection** that each **Group** has for itself

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_own_collection(collection uuid, make boolean DEFAULT true) returns uuid` | API | The one of the **Group** I work in; for whoever works by itself, of the one **Group** it works in. `collection` itself, when it is no such one or I may not see it. NULL: none yet, only with `make` false | `42501` I said a **Group** I do not work in. `23514` I work in none that may have one. `VX006` I work in several: the detail is `{"groups": [id]}` |
| `core_group_of_collections(collections uuid[]) returns uuid` | API | The **Group** in which something stands that is made into these: the one they stand in. NULL: there are none. Ids of the own ones, as `core_own_collection` gives them | `42501` one is not there for me; `23514` they stand in several **Groups** |
| `core_whose_own(nodes uuid[]) returns TABLE (node uuid, person uuid, at_group uuid, stands_for uuid)` | API | Of those the caller sees: `person`, in whose own **Group** it stands; else `at_group`, the **Group** it stands in, when the caller may hear of it. `stands_for`: of a **Collection**, the one of a **Package** of which it is the own one, NULL when it is none | |

It is made in a statement of its own, before anything is put in: a wall does not see a **Node** that the same statement made.

It stands in the **Group** whose it is, so whoever has a **Right** there has it on the **Collection** too. An **Automation** that works by a person's **Grant** files in that person's own while the **Grant** lives.

### `terms.sql`: how long things stay

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_let_go(most integer) returns integer` | inside | Goes on with the round of the day by at most so many **Nodes**: ends those that have rested, takes out texts and **Nodes** that are past their term. How many. As many as `most`: there is more | |
| `core_would_go(kind text, term jsonb, at_group uuid) returns jsonb` | inside | `{"texts": n, "nodes": n, "ends": n}`: what such a term, each number said, would take out and how many it would end, of what the caller sees. It takes nothing | `22023` no such term |

A term is `{"texts_days": n, "texts_last": n, "ended_days": n, "rests": {"field": F, "days": {V: n}}, "unnamed": {"days": n, "in": {K: F}}}`, any of them. `rests`: a **Node** whose field F has said V, and that nobody wrote for n days, ends by
itself, a finished job for example; then `ended_days` counts. `unnamed`: a **Node** whose id stands in no **Node** of the **Kind** K, in its field F, ends by itself once nobody wrote it for n days: a picture that was
never used, that another took the place of, or whose last person was erased. One that is named is never taken out. Where such a field is in no **Kind** in force, nothing ends. Nothing said: for ever.

Each of the numbers may be a **Setting** of the same **Package**: `{"ended_days": {"setting": "pages.removed_kept"}}`. Then whoever keeps the **Group** says how long. What it says goes for good, so such a **Setting** is a number with a
least value from 1 up, says that a change of it `deletes`, and has no `own_value`; an install refuses any other. A shorter time holds from a day after it was set: until then a slip can be put right. When a **Setting** is not to be had,
all stays. The days are counted once a day, so a thing goes at the latest a day after its last one.

### `declared.sql`: what a **Package** tells the core

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_declarations() returns TABLE (key text, package uuid, name text, value jsonb)` | API | By key, those in force for "all". Nothing in it is private | |
| `core_page_file(node uuid) returns text` | API | The text of a file that a **Package** at «all» brings for everybody, who are not signed in too: what `web.shell` or `web.host` names, while it is the text that was installed. NULL: every other **Node** | |
| `core_link_names() returns TABLE (code integer, name text)` | API | The names of links, codes from 100 to 999; 110 is the core's own. Only a **Package** at "all" brings one, and an install refuses a name or a code that is taken | |
| `core_declared() returns TABLE (key text, package uuid, name text, value jsonb)` | inside | The same rows as `core_declarations`, in no order; it becomes part of the question that asks | |

A declaration is a **Node** `{"kind": "GlobalDeclaration", "key", "value"}` in a **Setup** in force for "all". One key has one **Package**, and all it names is of the same **Package**. These keys are known; any
other stops the install as `miswritten`, and the answer names it:

| Key | What it says | Who reads it |
|---|---|---|
| `web.shell`, `web.host:<name>` | the pages the Brain serves | `api/server` |
| `account.new:<key>`, `account.first_grant`, `account.grant:<name>`, a name as a **Connection** has one | what a new **Account** gets | `accounts.sql`, `api/connections` |
| `meeting.hosts` | the hosts a link to a meeting may lead to: a list of plain names, `["meet.example"]`, with no scheme, port or path | `api/server`, for the **Broker** |
| `waiting:<name>` | a list of what waits for a person: `{title, kind, where, show, most}` | `api/tools` |
| `work:<name>` | whose **Nodes** are work for an agent; below | `api/tools` |
| `decided:<Kind>` | `true`: whoever makes, changes or ends such a **Node** decides something for its **Group**, as with a page that says how jobs are done; so it is the act `decide` and not `write` | `access/`, `life/` |
| `erase.keep:<Kind>` | what an erase keeps; never a **Grant**, a **Connection** or the key to one | `erase/` |

`work:<name>` has the form of [the contract of jobs](../../../shared/contracts/jobs/README.md): which **Kind** holds the jobs, which one what was asked for with them, and where in these stands what the agent is told.
One **Kind** may have several, of several **Packages** too. They all say the same `waits`, `asked` and `said`. The **Kind** of what was asked for says `stays`, and that of what its person said is `decided`.
An install refuses as `miswritten` what breaks this, and one that names a **Kind**, a field, a stage or a **Tool** that is not there. Each **Tool** is of the same **Package**, or of one that is in force here.

### `accounts.sql`: what **Accounts** get from **Packages**

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_give_new_account(account uuid) returns TABLE (key text, node uuid, said text)` | API | A row for each thing declared. `said`: `given`, `there` already, or `refused: ` and why. One that is refused never stops the others, nor the sign-in | `42501` neither this **Account**, signed in with all it may do, nor a Keeper of "all". `VX004` DETAIL `sign_in_again`. `23514` no person's **Account**, or it has ended |
| `core_give_everyone(most integer) returns integer` | inside | The same for at most so many who are here already. How many it looked at; 0: all were, since a **Package** last changed. What was taken back is not given again | |

Installing has one door of its own, `core_install`: [install/](install/README.md). It takes from the files here, beside what is named above:

| File | What the install takes from it |
|---|---|
| `new-form.sql` | `core_turned` |
| `kinds.sql` | `core_kinds_declared`, `core_kind_groups`, `core_form_fields`, `core_form_refuses`, `core_text_misses`, `core_kind_wrong` |
| `left-behind.sql` | `core_left_means` |
| `in-force.sql` | `core_package_of`, `core_kinds_of_core` |
| `automations.sql` | `core_made_to_run`, `core_triggers`, `core_not_at_a_group` |
| `versions.sql` | `core_kept_version`, `core_version_digest`, `core_version_number`, `core_version_in` |
| `own-collection.sql` | `core_own_collection_at`, `core_each_has_one` |
| `terms.sql`, `declared.sql` | `core_term_wrong`, `core_term_number`, `core_declared`, `core_declaration_wrong`, `core_links_named`, `core_link_wrong` |

How much a **Package** may bring, how many versions stay and when an install stops for a look is said by **Settings**: [`settings.sql`](../nodes/settings.sql), the one list of them.
