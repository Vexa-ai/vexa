# move

How everything in a Brain of version 1.6 gets into a new one, with the twelve tables. The older Brain is only read and stays whole. When the move is done, this folder is deleted.

- **Concern:** to bring what people wrote in 1.6 into a new **Brain**.
- **Without it:** whoever has a **Brain** of 1.6 would begin with an empty one.
- **With the others:** the new database is made by [create](../sql/create/README.md), and what is worked out from the rest by [health](../sql/health/README.md). [shared/deploy](../../shared/deploy/README.md) starts it from the image. Nobody else asks it.
- **Tried alone:** on a machine with Docker, started by hand ([tests](#tests)). The older Brain is the real one, taken out of git, and the people in it are invented.

**A Right on one Node becomes a Group.** In 1.6 somebody had a **Right** on a single **Node**; now it stands in **Groups** alone. So a **Node** that was shared with somebody gets a closed **Group** made for it, with the same people in it, each with the **Right** they had,
until the same day ([who-sees](who-sees)). Nobody reads more. Where the form of now cannot say what somebody had, they read less, and the last lines of `who-sees` count it. One thing is new: those who are in one **Group** see each other. `count` says for how many **Nodes** and **Groups**, by the class `people_who_come_to_see_each_other`, and without the founder's line for it nothing begins.

**Nothing of this ran since the rules were written anew.** The times below are of a run before that.

## Anna's note from last year

Last year Anna wrote a note, changed it twice, and shared it with Boris. In the new Brain it must be the same note, with all three texts, and Boris must still read it. And nobody else, though the tables are others, and
the rules by which one sees something are written anew. If one person more could read one note, that could not be taken back. So everything is counted on both sides, and the first number that is not right stops the move.

```
1  does the note fit?               its Kind has a line in the rules; without one nothing begins             count, misfits, rules
2  the note is carried over         with its id, its owner, its earlier texts, and who gave Boris the Right  take
3  is it all there?                 each table is added up, row by row, on both sides                        same-sums
4  what is said otherwise now       who keeps a Group, the Settings, the names                               put
5  what the rules say is done       a Package that is no more ends; what was written with it stays           by-the-rules
6  the Groups are made              Anna's note stands in a closed Group of its own, and Boris sees in it   who-sees
7  what was asked of an agent       stands beside the job, in a Node that nobody changes                     what-was-asked
8  no Automation runs yet           what happens now waits until the new Packages are installed             put
9  who reads the note?              Anna and Boris, as before. One more, and it stops                        same-sight
10 the door is opened               until here nobody could come in                                          move
```

Whatever goes wrong before the last line: it is begun again from the start with the same words.

## The files

Read these four with care:

- [rules](rules): **what becomes of what does not fit**, a line for each sort. What has no line stops the move.
- [by-the-rules](by-the-rules): **what the rules said, done**. The only step that ends something or changes a text.
- [who-sees](who-sees): **who had which Right, said in Groups**: every person sees in «all», but for who is marked as from outside, and has a closed **Group** of their own; an agent has one inside that of its person.
- [same-sight](same-sight): **does anybody see more than before**. It asks both Brains about all the **Nodes** that came along, for the two hundred who have the most **Rights**, the Worker and the Keepers of the Brain. To ask for everybody would take far longer.

The others need no reading to understand the move:

- [move](move): **the order of it all**, from the first look to the open door. [both-sides](both-sides): how the two databases are asked, and how a line is said.
- [count](count): **what does not fit**, by class. [misfits](misfits): the question behind each class.
- [what-was-asked](what-was-asked): **what was asked for with a job, in a Node of its own**. It carries nobody's yes.
- [who-comes-in](who-comes-in): **does whoever signed in before find their Account again**, by the **Settings** as they stand at the end. The move stops where none of those who kept the Brain would; where it counts `0 0`, none of them ever proved an address, and that is no Brain people use.
- [take](take): **one question to the older Brain for each new table**. [put](put): what the new form says with a link or a **Fact**. [same-sums](same-sums): is everything there.
- [written-since](written-since): **what would a way back lose**.

## What always holds

- **The older Brain is never written to.** It is asked as it was at one moment.
- **Nothing is left behind unsaid.** Every table, every **Kind** and every sort of what does not fit has its line, or it stops.
- **Nobody sees more than before**, but for the others in a **Group** and what a **Package** brought to a Keeper. One **Node** more, for one of those who are asked, stops the move. What they may change is asked twice, of both Brains in
  the same state: as somebody who signed in again just now, and as somebody who did so long ago (`long_ago`). A Keeper may change the name of «all» now, which nobody but the operator could: a line says how many (`keepers_who_may_now_change_the_name_of_all`).
- **Whoever could not act as a Keeper does not become one.** A guest who stands in the **Group** of the Keepers, and was never let to act as one, stops it (`keepers_who_could_not_act_as_one`), and it says what to do.
- **Nothing new goes out by a Site.** What a text says stays inside (`inside_only`) stays so, in the column of that name. One **Node** otherwise stops the move (`nodes_that_stay_inside_otherwise`).
- **Only an address that a sign-in proved is a proved one.** One more, or one that leads to somebody else, stops it (`addresses_proved_otherwise`).
- **What was given stays when the giver goes.** A **Right** higher or longer than its giver has one now (`rights_higher_than_their_givers`, `rights_longer_than_their_givers`) could not be given again; it holds as it did. A **Group** that no
  person keeps (`groups_that_no_person_keeps`) stays too: those in it see and write as before, nobody lets another in, and whoever keeps the Brain may move or delete it whole. It is written on each, so `run/verify` says them as `groups_nobody_kept_before` and not as a fault. One that was deleted stays deleted (`deleted_groups_that_no_person_keeps`).
  Whoever asked to be erased and is the last **Keeper** of a **Group** in which others work waits until another one is named there (`erases_that_wait_for_another_keeper`). Each is counted, and none stops the move.
- **Every Group the move makes has somebody who keeps it.** One that is made for what is no person, such as an **Automation**, is kept by whoever could change that for good
  (`groups_kept_by_whoever_could_change_what_they_are_for`), and where nobody could, by the Keepers of the Brain (`groups_kept_by_the_keepers_of_the_brain`). They see what is in it; `same-sight` counts that apart.
- **No program is let in by the move, and no guest into «all».** One **Right** of either stops it (`programs_with_a_right`, `guests_with_a_right_in_all`).
- **What somebody typed never becomes the Brain's own word.** One such **Fact** stops it (`typed_and_still_the_brains_word`).
- **An erase still takes the address.** One that it would leave, or that somebody sees on its older **Node**, stops it (`addresses_an_erase_would_leave`).
- **Nobody comes in until all is right.** The last line of the move opens the door.
- **It prints names and numbers alone**, never a word that a person wrote.
- **No older Automation, Tool or Mapping runs.** They are said in the older language, and the new check refuses each. The Packages bring new ones; what somebody wrote by hand is named, one by one.
- **It fills only a new database, or one that it filled itself.** Any other it refuses.

## How long it takes

Tried on an invented **Brain** of the size of the live one: 80,691 **Nodes**, 312,612 links, 960,124 **Facts**, 1 GB, on 4 cores, 8 GB and a disk that syncs. The last run took 224 seconds, on a machine that others worked on too.

| | Seconds |
|---|---|
| what does not fit (`count` alone, too, while the older Brain works on) | 20 |
| all twelve tables, and each added up on both sides | 95 |
| what the rules say | 36 |
| what is worked out made again, and compared | 60 |
| who sees what, asked for 45 people about 20,000 **Nodes**. For two hundred about all of them it is reckoned at 4 minutes, and not measured | 13 |
| then the **Packages**: the look 25, the look with what stays 40, the install itself (on a machine with much else to do: up to 168) | 51 |
| after it, while everybody works: 38,200 links of meetings turned by the **Worker** | 171 |

**Not tried yet**: the live Brain itself. Nobody has run `count` on it, so which of the classes below it has, and whether there is one more, is not known. Nor did a **Broker** with real keys stand beside a moved Brain.
A meeting of before opens with its words only once its person has connected Vexa Meetings here: the words lie there, and it is asked for them when somebody opens the meeting.

## How it is run

```
core/move/count <older database>                       what does not fit. The older Brain works on
core/move/move --beside <older database> <new one>     a trial. The older Brain works on, and the new one is never opened
core/move/move <older database> <new one>              the move
```

In the image `shared/deploy/run/carry` does the last, and its settings stand in its first lines. Each step prints a line, `<name> <older> <newer> <seconds>`. It stops with `stop <name> <how many>`.

**Before it**
- The empty new Brain was tried, and a trial with `--beside` went through on a copy.
- On the servers it is looked up whether `BRAIN_PQ_MODE` or `VEXA_PQ_MODE` is set. With it the **Broker** would refuse the new Brain.
- The API and the Worker of the older Brain are stopped, and `CONNECT` is taken from `core_app` and `PUBLIC`. The move looks, and does not begin while anybody could come in.
- No erase of an **Account** is under way, and nothing waits for a run or in a queue; else `count` says so.

**After it, in this order**
1. The API is started with `BRAIN_IDS_FROM=<id>`, the last line of the move. From it the id of an **Account** follows, as before. Without it everybody who signs in would be somebody new.
2. A **Keeper** signs in. Nobody has to do anything for that: every way in is written down again by the first sign-in.
3. A **Keeper** sets `install_seconds` to 300, and back to 55 when all is in: `POST /v1/setting` with `{"key": "install_seconds", "value": 300}`. This one install reads every text of the older Brain, and what takes longer than
   the **Setting** says is taken back whole. At the size of the live one it took 51 seconds, and longer on a busy machine.
   Then the **Packages** are installed, each one that has a line `stays` in `rules` among them, all in one request and each with a version above the one it had: what one gives up, another takes only there.
   What the older ones had and none brings any more is shown before, and whoever installs says what becomes of it, in `decided`: on the invented Brain `PrivateNote` of CRM and `GroupNote` of Shell. Until then nobody sees their pages and **Tools**.
   One **Package** alone is refused while it stands on another that only the move brought: nobody has the files of that one yet.
4. Beside the running **Broker**, with its settings, `python -m vexa_broker.hooks.end_personal` is run, once. It prints how many addresses for events ended: those that belong to no **Connection** (the last of the founder's below).
5. A **Keeper** of «all» switches the **Automations** on: `POST /v1/setting` with `{"key": "worker_on", "value": true}`. The move left them off, also where they were on before. What happened since then begins now, if not more than two days have gone by (`change_keep_days`).
6. `shared/deploy/run/verify` is run, and its last line is `PASS`. It runs each night too, and until step 5 is done it fails, so a forgotten one is heard of the next morning:
   by the line `worker_is_off`, which says since when, and that what waits is lost after two days.

**If it must go back**: [written-since](written-since) says how much was written since the first line of the move. The older Brain gets its `CONNECT` back and is started. What was written since is lost.

**What the move does not touch.** All keys are at the **Broker**, and stay there. So do the addresses at which a service sends events: for a **Connection** the new Brain made, the **Broker** ends it with the **Grant**. One that
somebody switched on in the older Brain without a **Connection** stands in no table here, and nobody reads what comes to it any more: step 4 ends it. The **Broker**'s table `recap_use`, tokens counted for recaps, stays there untouched until the move: nothing reads or writes it any more, and after the move it can be dropped.

In a **Group** that a **Package** brought no person works any more. What somebody wrote into one before stays where it lies, and whoever could read it still can. A key of one's own that was shared with such a **Group** opens nothing for the others in it. The move ends that **Right**, says how many, and the key stays its owner's.

**What it does to texts.** Eleven **Kinds** are written otherwise in the new **Packages**: a time in UTC, a second as a number, another name for a field. Those texts are edited, the text before is kept, and one line says how many of each
**Kind** (`in_the_form_of_now`), another what could not be read (`left_out`). What an older **Kind** had promised of its fields counts no more: the new **Packages** say each anew, and would be refused for every field that goes.
A field that the new form has not stays in the text, and no page shows it. The older links of a company to its country, its industry and its sector stay as they are too, and no page shows them: the new CRM has other ones.

**A job of before waits for its person.** An agent takes a job only by the yes of whoever asked for it, and that yes is for a **Node** that nobody changes. The older Brain had no such **Node**, and kept no yes that could be
shown to be a person's. So each job gets one, with what its text said, and no yes: its page says that nobody asks for it as it stands now, and its person asks anew. Who pays and how much they agree to then. An agent of their own may take it in a chat at once.

**Four things the older Brain said otherwise, or not at all.** They are done in [by-the-rules](by-the-rules), once it is known who is a `User`; [who-sees](who-sees) makes the **Groups** after that.

| | In 1.6 | Here |
|---|---|---|
| **It stays inside** (`inside_only`) | no rule knew the word. Somebody may have written it into a text | a column beside the text, and the word is out of the text. Any word but a plain no is a yes |
| **The proved address** | a **Fact** `verified_email` that the operator wrote at a sign-in, on a **Node** of its own for each person. The address in the text of a `Person` is no proof: they could write it too | the newest is a row in `pass`, by which it leads to them at a sign-in. Where the text of the `Person` said the same one, it is a **Fact** on the **Account** too, with the source `signin`, which whoever sees the **Account** is told. Where it did not, only a sign-in reads it (`addresses_only_a_sign_in_reads`), until they prove it here. If two **Accounts** proved the same one, neither has it: it is of whoever signs in first (`people_who_proved_the_same_address`). One that is only in a text is not proved (`addresses_only_typed`). |
| **The programs somebody let in** | written down nowhere. Whoever had such a key acted as the person, in everything | none is let in: each person does it anew, and says what it gets. Nobody knows how many there are; `people_whose_agents_worked_here` says how many people had an agent at work. A **Node** that only calls itself a `Program` ends, without a **Right** (`programs_to_let_in_anew`) |
| **From outside** (`from_outside`) | no rule knew the word. It is there only if somebody wrote it about themselves | the word is out of the text, and they are a guest: no line in «all», their own closed **Group**, and the **Groups** they were let into. The next sign-in that is more than an invitation gives them the line |

The older **Node** with the address (`identity:<person>`) is that person's here and stands in no **Group**. So an erase of them takes it, and nobody sees it, they neither: the address is on their **Account**.

A **Node** that only calls itself a `User`, an `Account` or an `Identity` is an **Account** here, but nobody signs in to it: who signs in has the **Right** on themselves, and this has not. It gets no line in «all» (`accounts_nobody_signs_in_to`).

**What the Brain wrote, and what somebody typed.** The Brain of now speaks by fourteen sources (`core_reserved_source`). In 1.6 anybody could write four of them where they may change something. Here is how the two are told apart; what was only typed has the source `core:moved`, and `only_typed:<source>` says how many.

| Source | 1.6 wrote it itself | So it stays |
|---|---|---|
| `setting`, `switch`, `turn` | never | none |
| `signin` | the address and the limit of a person, both as its operator; what a person said of their own erase, in their name on their own **Node** | these alone. Two more that 1.6 wrote are not among them, for nothing reads them here: what the doors for test people noted, and that an erase failed. So `only_typed:signin` counts those too |
| `consent` | never: it is the word of the person, and 1.6 took it only from them, on their own **Node** | all, as their own word. It lets nobody in until a Keeper says yes too |
| the other nine | yes, and it refused them to everybody else, in any spelling | all |

**What people notice afterwards.** Each program that works for somebody, such as Claude, is let in anew, once. Old jobs of agents go after 30 days, as all jobs do now. The calendar is connected anew, once, and plans what is still to come once more:
so a meeting it had planned before ends with the move, or each would stand twice. One on which somebody wrote, or which they tied to something or shared, stays beside the new one. Two lines say how many of each. An end can be undone.
Who was connected to Vexa Meetings disconnects and connects it again, once.

## What only the founder can decide

The first eleven sorts of older data have no line in `rules` yet. If there is one of a sort, the move stops, and the line that is missing is the founder's to give. So it is with `people_who_come_to_see_each_other`, whose line sleeps in `rules`. A is what is proposed. The older Brain stays whole, so nothing is lost by either.
The twelfth is at the **Broker**, and stops nothing.

| | What there is | A, proposed | B, and what it costs |
|---|---|---|---|
| 1 | **Nodes** of a **Kind** no **Package** has any more | `kind:* stay any`, one line for all: whoever could read one still can; no page or **Tool** works with it | `go`: it is not in the new Brain. Shorter lists, and only the older Brain still has it |
| 2 | **Packages** in force that the new Brain has not, and those of single **Groups** | `ends`: its **Automations** stop, what was written stays, and no other **Package** can have its names. Billing is one of these, and only a copy: what people pay is kept at vexa.ai and at Stripe, and goes on there. 37 of the 46 older ones end so. The line stands in `rules` and sleeps until the founder says yes | `stays`: it stands still, for its **Automations** and **Tools** are in the older language, and nobody else can have its names. Step 4 refuses until somebody writes it anew and installs it |
| 3 | **Collections** nobody declares any more | `stay`: exactly those see it who saw it | `shut`: only the Keepers of «all» do. Safer, and people lose sight of what they wrote |
| 4 | What people wrote and does not fit: a wrong form, the same twice, an owner who is gone, a **Right** nobody gave, a mark set by hand | keep it as it is, by the word in the table below | none: mend each by hand in the older Brain first. Days of work, and it changes what people wrote |
| 5 | What only an older version of a **Package** showed or had in force | what the newest text says counts: `unseen`, `not_in_force`, `as_it_reads`, `opened`. So a **Kind** that no text closes can be written again | none: mend it in the older Brain first |
| 6 | **Limits** and **Settings** somebody changed | `setting`: it holds as before. One the new Brain has not: `leave` | none: whoever wants another value sets it after the move |
| 7 | Work that had begun or was to begin | `over`: it is said to have failed, and a person begins it again. A job an agent had taken waits, until its person asks for it anew: `count` says how many (`session.had_a_job`). What stands in the older queue: `leave` | none: wait until no work is left. The Brain is shut longer |
| 8 | A second way to sign in, added later | `added_anew`: they sign in the first way and add it again; they are told before | none: the older Brain kept only a hash of it |
| 9 | An **Automation**, **Tool** or **Mapping** somebody wrote by hand for one **Group** (`by_hand`). `count` names each by its id | `stands_still`: it does not run, and that **Group** is told before the move | none: somebody writes it anew in the new language after the move. If it cannot wait, the move waits |
| 10 | **Nodes** that could not be ended while another one lived (`link_keeps`) | `leave`: whoever may change one can end it, and bring it back | none: the new Brain has no such protection. To have it again, it is made anew as a feature. Most likely there is none: `count` says it |
| 11 | People who sign in, and of whom CRM keeps an employer, a manager or a title (`person_with_work_who_signs_in`) | `one_user`: they stay one **Node**, a `User`, with all that was written of them and all their links. But CRM lists them no more among its people and those of a company, and its **Tools** do not change them | two **Nodes**: the `User`, and a `Person` of CRM with the employer, the manager and the title, tied as the same one. CRM is whole, but one human stands twice, for each meeting and promise somebody says to which of the two it goes, and who sees the second is proved anew. It is not written yet |
| 12 | Addresses for events that people switched on themselves in the older Brain, at the **Broker** | they end in step 4: what is sent there is refused from then on | they stay until their person is erased: they go on taking what a service sends, and nobody reads it |

`count`, on a copy, says how many there are of each. The exact classes follow: the word in brackets is the class, the words behind it are what a line may say.

**Kinds that no Package has any more** (`kind:<name>`: `stay`, `move:<Kind>`, `go`). A **Node** that stays can be read by whoever could read it, and nothing works with it.
- Of sales: forecasts, prices, decisions about the plan, events of a channel, capacity, who hosts it themselves.
- Of people: older private notes, **Accounts** at Vexa and their use, requests for bots, research about a person or a company, figures of repositories, countries, industries, sectors, tags, sources, pictures.
- Of jobs: how each is done, and what people corrected in it (`JobPractice`, `JobRule`, `Role`).
- Of tasks, calls and support: actions, topics, preparations (`Brief`), kept texts and guests, outcomes, tickets.
- Of the older wiki and the panel: notes of a **Group** (`GroupNote`), fields people made for themselves. Of the older wiki the founder wants nothing taken over: for `GroupNote` that may mean `go`.
- The older versions of **Packages** (`PackageRelease`). Here `go` is proposed: the new Brain cannot go back to one, and would take its number for used.
- Of every other older **Package**: letters, documents, chats, bookings, options, plans, partners, subscriptions, visits to the site, and so on. `count` names each with its number.

**Packages** (`package:<name>`: `stays`, `now:<name>`, `ends`; `package_of_a_group`: `stays`, `ends`). Each that is in force and that the new Brain has not. To end one stops its **Automations** and closes
its **Kinds**; what was written stays. If another **Package** brings what it had, the line is `now:<name>`: `ends` would refuse the install.
So People goes over to CRM, which brings `Company`, and Jobs to Shell, which brings `AgentJob`. Several may name the same one: all come together in it.

**Collections that nobody declares any more** (`collection:<name>`: `stay`, `shut`, `brought`). With `stay` exactly those see it who saw it, and it belongs to no **Package** any more, or the next install would take back the
**Rights** in it. With `shut` only the Keepers of «all» do. `brought` is for one that a new **Package** brings under the same name.
Four were `closed` in the older **Packages**: `people:vexa-accounts`, `calcom:bookings`, `discord:community`, `website:traffic`. By that word an install was refused that would have shown them to
somebody else. The word is gone, and who sees them is not changed by that: the look before each install names everybody who would see more.

**What people wrote and does not fit**

| Class | What it is | What a line may say |
|---|---|---|
| `form_unfit:<Kind>` | a text that does not fit the form of its **Kind** | `keep` as it is |
| `ended:<Kind>` | what somebody ended | `keep`, ended |
| `text_twice` | the same text twice, of one owner | `keep` both |
| `name_for_two_nodes` | one name that leads to two **Nodes** | `the_one_that_answered` keeps it, the other is found by its id |
| `owner_gone` | a **Node** whose owner is not there | `to_the_brain`: the **Account** of «all» owns it |
| `right_nobody_gave` | a **Right**, and no **Fact** says who gave it | `keep` |
| `condition_in_another_text:<Kind>` | a condition in the older words, in a text nobody installs again | `keep`: it is read by nobody |
| `link_keeps:<Kind>` | a link `keeps`: a **Node** of this **Kind** could not be ended while another one lived. Only by the API could one be made; no **Package** makes any | `leave`: the link ends, its **Facts** say that it was there, and whoever may change the **Node** can end it |
| `person_with_work_who_signs_in` | somebody who signs in, and whom CRM knows by an employer, a manager or a title | `one_user`: one **Node** of the **Kind** `User`, with all its links |
| `meeting.planned_by_a_calendar` | a meeting still to come, from a calendar | `brought_again`: it ends, but not where somebody wrote on it, tied it to something or shared it; `leave`: all stay, and stand twice once the calendar is connected anew |
| `node_marked_by_hand` | somebody marked it as checked, kept or replaced | `leave` the mark behind |
| `meetings_of_several_services` | meetings of more than one Vexa, whose numbers may be the same | `as_one` |
| `seen_only_in_an_older_version` | what only an older version of a **Package** let people see | `unseen` |
| `setup_replaced` | an older version of a **Package** | `not_in_force`: it stays as a **Node** |
| `kind_in_force_otherwise`, `declaration_in_force_otherwise` | the older Brain kept something else in force than the text of its **Package** says | `as_it_reads` |
| `kind_closed_and_nobody_says_it` | a **Kind** that is closed though no **Package** says so | `opened` |

**Limits and Settings**

| Class | What it is | What a line may say |
|---|---|---|
| `limit_set:<name>` | a limit of the whole Brain | `setting`: it holds as before. One the new Brain has not: `leave` |
| `limit_of_an_account:<name>` | a limit of one **Account** | `setting`, and [rules](rules) says so for the two there can be: it is one in «all» for this **Account**. The lowest counts, so one above the limit of the whole Brain gives no more than that |
| `limit_no_fact_says` | a limit that no **Fact** tells | `leave` |
| `setting_gone:<name>`, `depth_of_collections_limited` | a setting the new Brain has not | `leave` |

**Work and sign-ins**

| Class | What it is | What a line may say |
|---|---|---|
| `run_still_waits` | an **Automation** had begun or was to begin | `over`: it is said to have failed, and is not begun again |
| `waits_in_a_queue` | something waits in the older queue | `leave` |
| `erase_due_the_older_brain_does_not_know` | somebody asked to be erased, and the older queue has nothing of it | `as_asked`: it goes along with its day, and the new Brain erases them once that has come, at its start if it is past. Nothing brings them back, so the line in `rules` is for one and sleeps until the founder says it |
| `way_in_added_later` | somebody signs in by a second service too. The older Brain kept only a hash of it, from which the new one cannot be made | `added_anew`: they sign in the first way and add the second again. Whoever comes by the second first becomes somebody new, and it cannot be added any more |
| `by_hand:<Kind>:<id>` | an older **Automation**, **Tool** or **Mapping** that a **Package** of a single **Group** brings: somebody wrote it by hand | `stands_still`: it stays as a text and does not run |

For some there is no rule, for the older Brain must be put right first: a link to nothing, a **Package** in force without its link, an earlier text that is missing or told in two ways, an erase that is under
way or told with two days, a used consent that no **Fact** tells, a kept place whose form nobody knows.
A name among those of a **Group** on a **Node** which that **Group** may not change for good (`name_in_a_group_that_may_not_change_it`) has none either: it could lead the others to what they may not see. `count` says how many, and
the founder what becomes of them.

What the machine kept about something that is gone, and what is over in minutes, has its line in `rules` already.

## What becomes of each older table

| Older | New |
|---|---|
| `node`, `core_creator`, `node_end` | `node`: `owner`, `ended`. The reason and the day of an end are in its **Fact**. A `Person` who signs in is a `User` now; any other stays a `Person` |
| `link`, `release_right`, `core_declared_right`, `clock_place` | `link`: `through`, `told`. Kind 4, the same one, has the number of `SameAs`. Kind 7, `keeps`, ends |
| `fact`, `node_rev` | `fact`: the text before an edit is in `before`. A `verified_email` stays where it was, and the newest is said once more on the **Account** and in `pass`. What the Brain itself says is in the words of now; so is what came of a meeting (`recap`), and where something was learned (`source`) |
| `core_setting`, the record **Limits** | the **Facts** of the **Settings** |
| `own_delete` | nothing to move: its **Facts** say it. If the two do not say the same, it stops |
| `sight_due` | `link.until` of that **Right** |
| `change`, `change_in`, `change_top` | `change`. The numbers go on above the highest |
| `run_note` | nothing: nobody reads what a run noted |
| `run`, `run_kept`, `run_due` | `run`, `cursor`. How far a service was read is kept in the form of now, so the next question goes on from there |
| `receipt`, `tool_session`, `meter` | `done`, `session`, `usage` |
| `session_end`, `used_once` | `pass` |
| `core_declared_node` | a **Fact** on that **Node** |
| `node_key` | the **Facts** of the names. What was named within a **Group** keeps that name, and is found by it first |
| `closure`, `hand`, `right_end`, `cgrant`, `search_doc`, `sort_key`, `sort_kind`, `consent_open`, `consent_used` | made again from the links and **Facts**, or read from them |
| `landed` and what begins with it, `setup_name`, `core_boxes`, `core_worker_id`, `core_reserved_source` | read from the **Packages**, or found by name. The Worker and the **Broker** have the ids they have in every Brain |
| `core_carry`, `lapse_sweep` | nothing to move: open work is found again from the links |
| `core_erasing`, `core_pass`, `core_sweeping`, `core_trimming`, `core_waits`, `durable_mark`, `search_doc_due` | nothing: empty as soon as a write is over |
| `node_now`, `signin_code`, `queue_open`, `queue_claimed`, `core_write_*` | stay in the older Brain |

## Doors

This is for whoever runs the move. To understand the folder it is not needed.

It is run by whoever may become `core_owner` in both databases. Nothing else calls anything here.

| Door | Takes | Gives |
|---|---|---|
| `move [--beside] [<older> <new>]` | two databases, or `OLDER_DSN` and `MIGRATE_DSN`; `OLDER_PEOPLE`, `OLDER_DOMAINS` and `OLDER_OPEN`, who may sign in, unless it runs `--beside`; `OLDER_STEP_UP`, if it let guests act as Keepers, their ids; `RULES`, `BROKER_ID` | a filled Brain, a line for each step, at the end `BRAIN_IDS_FROM=<id>`. Exit 1 at the first thing that is not right |
| `count [<older>]` | the older database, or `OLDER_DSN`; `RULES`, `BROKER_ID` | a line for each class. Exit 1 if one has no rule |
| `same-sight <older> <new>` | both, and nobody else in them | how many **Nodes** each sees and may change. Exit 1 at one more than before |
| `psql -d <new> -v moment=<time> -f written-since` | the time in the first line of the move | counts of what was written since |

### Tests

On invented people alone, on a machine with Docker. What [moves_test.py](tests/moves_test.py) makes there is called `brain-trial-move-<mark>` and something behind it, and it takes away nothing else ([boxes](../../shared/deploy/proofs/boxes)). `tests/rules.trial` lets everything go along and is for them only.
- [older_texts_test.py](tests/older_texts_test.py) The new check refuses every older **Automation**, **Tool** and **Mapping**, so none runs half understood. It needs no database.
- [moves_test.py](tests/moves_test.py) An older Brain is filled, stopped by what has no rule, moved, broken off in the middle and moved again, and every part of it is looked for.
- [answers_test.py](tests/answers_test.py) The older Brain and the moved one are asked the same questions, by `shared/load/same-answer`: some 5,000 answers, and only the differences that `shared/load/answers/meant.json` names.
