# reading

Every way to read the **Brain**: to find something, open it, go along its links, count, and hear what is new.

- **Concern:** to give somebody what they ask for, out of what they may see.
- **Without it:** everything would be kept, and nobody could find it again.
- **With the others:** it asks [access](../access/README.md) about every **Node** an index names, and says a condition in the language of the [contract](../../../shared/contracts/language/README.md). The API asks it for every page and **Tool**;
  [work](../work/README.md) takes old news away through it.
- **Tried alone:** the stories of `tests/` are played on a new database that holds `core/sql` up to this folder and nothing that comes after it: `reading.py` plays [reading.txt](tests/reading.txt), `site.py` [site.txt](tests/site.txt), and `conditions.py` the
  examples of the language. What comes before it is real: nothing stands in.

## Anna looks for the offer for Acme

Anna types «offer Acme» and wants only those that are still open. This is what happens, and which file does it:

```
1  where may Anna look at all?       what is in a Group where Anna has a Right                             find.sql, by the lists of holders.sql
2  which of these may fit?           an index names ten Nodes with these words, the newest first           find.sql
3  may Anna see each one?            asked of access, one by one: seven, not ten                           find.sql
4  is it still open?                 the condition `state is open` is asked of each text: three            condition.sql
5  Anna opens the first              the text, its links, who else sees it, what was done to it            open.sql, walk.sql, rights-on.sql
6  Anna leaves the page open         Boris changes the offer, and Anna sees it at once                     changes.sql
```

Three offers come back. That there were ten, Anna is not told.

An index only makes a search short. It never decides who sees what: each **Node** it names is asked of [access](../access/README.md) again, every time.

## The files

Read these with care, they decide what somebody is told:

- [find.sql](find.sql): **which Nodes fit a question**, in which order, page by page: by words, by a condition, by where they lie, by what they are linked to.
- [open.sql](open.sql): **one Node or many**, with as much of each as is asked for; and an earlier text.
- [rights-on.sql](rights-on.sql): **who has a Right on a Node**, whether anybody but the caller may change it, and all that somebody gave to others.
- [own-links.sql](own-links.sql): **the links of a Node that are the caller's own**, found without going through those of strangers.
- [walk.sql](walk.sql): **from a Node along its links**.
- [site.sql](site.sql): **what a guest of a Site finds, watches and is told by name**, and what its maker is told before they share it.
- [changes.sql](changes.sql): **what is new since the last time**, and how nothing of it is missed.
- [reader-places.sql](reader-places.sql): **how far each reader got**, so that after a restart it goes on from there, and no hour of a clock is left out or done twice.

The others:

- [condition.sql](condition.sql): **does a Node fit a condition**, such as «due before Friday», and what each value in it comes to.
- [count.sql](count.sql): **how many, and how much together**: the deals of each month, and what they are worth.
- [ladder.sql](ladder.sql): **how much hangs on each step of a ladder**: of every place the people, the companies and the open deals in it and below, by one question.
- [like.sql](like.sql): **what is like a new thing**, asked before it is made: is it there already under this name, or nearly this one.
- [holders.sql](holders.sql): **with each Node, in which Groups and Collections it is**. A search starts there, and so never goes through what is somebody else's.

## What always holds

**What somebody is told**

- A **Node** that somebody may not see is for them as one that is not there. Nor is it told that somebody else, whom they do not see, has a **Right** on a **Node** they see.
- «United States» stands in the **Brain** once, and people who know nothing of each other tie theirs to it. No answer, refusal, short page or news tells one of them that the others did, and none waits for what they tied: a search along
  links goes through the caller's own alone, and a link that a **Package** named changes nothing on the **Node** it leads to, neither its version nor its time, and takes no lock there that another such write waits for. Why, and what the time may still tell inside one's own **Groups**, stands in [own-links.sql](own-links.sql).
- An earlier text, and what the **Brain** noted of a **Node**, is told only to whoever may `recall` it. That is an act of [`rules.sql`](../access/rules.sql), and no file here asks for a **Right** instead.
- A program that asks for its person is told only what both may see.

**Nothing is left out in silence**

- What is too much for one answer comes in pages. A page may be short, even empty, and still say that there is more.
- A search along links goes along all that are the caller's own. A step that leads to more than 5000 **Nodes** of theirs, a **Setting**, is refused.
- A list in the order of a field has to be sorted whole. With too many **Nodes** it is refused, and not cut short. A count of too many says that it is only a part.
- In the order of a field, a **Node** that does not have it stands last, whichever way the list goes.
- In an order a whole day counts as its beginning in UTC, and so stands among the moments. What is stored and answered stays as it was written.
- News is never missed. A change gets its number only when its write is over. So a slow write is heard of later than one that began after it, but it is heard of.
- News is kept some days. Whoever was away for longer is told so, and reads all again.

**A search and an Automation judge alike**

- A condition is written in the language of [`shared/contracts/language`](../../../shared/contracts/language/README.md), and both run the same examples of it. A word that a search does not know is refused.
- What cannot be worked out is nothing, and nothing never counts as yes.

**What costs much.** A search by words, or in the order of a field, goes anew through all that somebody has with these words, for each page, and one along links goes through all that is the caller's own at each step, when strangers
may tie theirs there too.
The **Rights** on a **Node** are all gone through, for they are counted. And **Facts** of a kind that is seldom there cost all the **Facts** of the **Node**. These end only with the time that a request may take.

## Doors

This is for whoever writes code that calls these functions. What holds for every folder, the codes too, stands in [core/sql](../README.md).

**A page.** Its lines are followed by one more, always, with no id: its `place` says where the next page begins, and is handed back as `after`; NULL: that was all. A `place` may name what the caller does not see, so the API seals it before
it goes out. `most`: how many lines; the API has looked that it is not more than the **Setting** `page_most`. About a **Node** the caller does not see there is no line at all.

The API has also looked at the form of what it sends: what the tables call a condition, an order or a field is one.

### Find and open

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_find(kind text, words text, cond jsonb, within uuid, right_of uuid, sorted_by text, ended boolean, after jsonb, most int, linked jsonb DEFAULT NULL) returns TABLE (id uuid, place jsonb)` | API | A page. All that is given must fit; NULL asks nothing. `within`: a **Collection**, at any depth. `right_of`: the caller, or a **Group** they are in. `linked`: ways along links, below; not for a guest of a **Site**. `sorted_by`: `new`, `changed` or `record.<field>`, the newest or greatest first; `-` in front turns it round. Times and numbers go by their number, before texts by their first 200 letters | `54000` too many to sort, or a step that leads to too many. `22023` a word in `cond` that a search does not know, or `linked` from a guest |
| `core_read_nodes(ids uuid[], wants jsonb) returns TABLE (id uuid, kind text, rev int, owner uuid, by uuid, at timestamptz, ended timestamptz, may_change boolean, may_share boolean, inside_only boolean, bytes int, by_keeper boolean, stands_in uuid, body text, facts jsonb, links jsonb, rights jsonb)` | API | A line for each one the caller sees, in the order of `ids`. A line without a `rev` was not read any more, for `bytes` was reached: whoever asks goes on from it. `inside_only`: it never goes out by a **Site**. `bytes`: the size of the whole text. `by_keeper`: a **Keeper** of «all», or its **Account**, wrote the text there is now, and no **Automation** or job did. The last four are NULL unless `wants` names them, below | |
| `core_text_at(node uuid, rev int) returns TABLE (body text, by uuid, at timestamptz)` | API | That version. `body` NULL: it is no longer kept. No line: there is none, or the caller may not recall it | |

`linked` is `[{"to": [uuid], "steps": [{"kind": int, "way": "out" | "in", "upto": int, "of_kind"?: text}]}]`. Each way is read as a sentence from the **Node** that is found: «works at a company, which lies in Finland» has two steps, and `to` is Finland. One
**Node** of `to` is enough; of several ways each must be there. Where one of several is enough, `{"any": [way, way]}`, one to three of them, stands in the place of a way, and never inside another `any`. `upto`: the same link one to so many times, for a company may lie in a city, and the city in Finland. `of_kind`: of this **Kind** is the **Node** at the end of the step: a deal is about a company and about a person, and only the company counts. `kind`: a number that a **Package** has, 100 and up. What lies on the way
and is not seen, or has ended, leads nowhere, and nobody is told so.

| In `wants` | Form | What comes |
|---|---|---|
| `bytes` | number | no more than about so much is read, the first **Node** and one **Fact** of each always. Left out: all of it |
| `body` | `true`, or `{"fields": [text]}` | the text, or only these fields of it |
| `facts` | `{"most", "after", "kinds": [text], "by_core"}` | `{"lines": [{"id", "body", "source", "by", "at"}], "place"}`, the newest first. `kinds`: the `kind` of a **Fact**, or what the core did, such as `node.edit`. `by_core`: only what the core did, and nothing that somebody called so. What the core did is told only to whoever may change the **Node**; an edit then has the text before it, as `prev` |
| `links` | `{"most", "after", "kind", "ended", "kinds": [text], "fields": [text]}` | `{"lines": [as core_links_of], "place"}`. `kinds`: of the other **Node**. `fields`: each line whose other **Node** may be read has these of it as `body` |
| `rights` | `{"most", "after"}` | `{"lines": [{"holder", "kind", "readable"}], "place"}` |

### Links and Rights

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_links_of(node uuid, kind smallint, way text, after jsonb, most int) returns TABLE (id uuid, kind smallint, way text, until timestamptz, by uuid, at timestamptz, ended boolean, readable boolean, looked int, place jsonb)` | API | A page. `id`: the other end; `readable`: the caller sees it. `way`: `out`, `in`, or NULL for both. `kind` NULL: every link that a **Package** named. Which links are listed is told in [walk.sql](walk.sql). `looked`, on the last line: how many links were gone through, of those that the caller sees, so that a walk of many steps can bound what it costs | |
| `core_rights_given(after jsonb, most int) returns TABLE (holder uuid, address text, node uuid, kind smallint, state text, until timestamptz, by uuid, program text, at timestamptz, place jsonb)` | API | A page: every **Right** in a **Group** that the caller and their programs gave and that has not ended, where they still see the **Group**, the newest first. `state`: `now`, or `sent` to an `address`, and then `holder` is NULL: nobody came in by it yet. `program`: the name of the one that gave it | |

Who has a **Right** on a **Node**, or in a **Group**, comes with it, by `rights` of `wants`. `kind`: 2 see, 3 change, 4 keep. Only whom the caller sees; who keeps the **Group** is told everybody in it, and each **Group** that has a **Right** there, by the id alone if they do not see it.

### What is like a new thing

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_like(kind text, name text, near int) returns TABLE (id uuid, called text, likeness real, same boolean)` | API | Of this **Kind** all of the very same name, in small letters (`same`), then the `near` nearest of the others, from the **Setting** `like_from` on. `called`: which of its names it is, `name` or one of the list `also`. «Bakery» finds «Bakeries», «Sales Head» the «Head of Sales» | |
| `core_same(kind text, field text, value text) returns TABLE (id uuid)` | API | Those of this **Kind** with this very value in this field, in small letters: one domain is one company | |

Both tell only what the caller sees and what has not ended, and never refuse. Of a usual name they look at no more than the **Setting** `like_look_most` says, and the nearest of those are the answer.

### Count

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_tally(cond jsonb, by text[], bucket jsonb, of text) returns jsonb` | API | `{"buckets": [{"at", "n", "value"?, "groups"?: [{"values", "n", "value"?}], "other"?}], "counted", "skipped"?, "partial"}`. It counts what `core_find` finds for the same question; `partial`: there were more than `find_sort_most` | `54000` more steps of time, more groups, or more **Nodes** at the end of a step, than the **Settings** allow |
| `core_tally_ladder(ladder jsonb, counts jsonb) returns jsonb` | API | `{"steps": [{"id", "up": [uuid], "body", "n": [int], "groups": [null or [{"values", "n", "value"?}]]}]}`: each step on which something hangs, and all above them. `n` and `groups` have one place for each of `counts`. `up`: the steps right above it. Below | `54000` more **Nodes** to count, or at the end of a step, than the **Setting** `ladder_count_most`, or more groups than `count_cells_most`. `22023` a guest of a **Site** |

- `cond`: `{"kind", "words", "where", "within", "linked"}`, as in `core_find`. A field is `record.<name>`.
- `by`: one or two fields: a group for each value. The greatest `count_groups_most` are named, all others are one more, `other`.
- `bucket`: `{"time": field, "every": "hour" | "day" | "week" | "month", "from", "to"}`: each step of time by itself, those with nothing in them too.
- `of`: a field whose numbers are added up, as `value`, a text of digits. `skipped`: so many have no number there.

A ladder is **Nodes** of one **Kind**, each tied to the one above by one link: Turku lies in Finland, Finland in Europe. The pages of **Packages** ask for it: a map, or a list of steps, with the numbers beside each.

- `ladder`: `{"kind", "link": int, "fields": [text], "under": uuid or null}`. `fields`: what comes of the text of each step. `under`: only this step and what lies below it.
- `counts`: `[{"where": {"kind", "words", "where", "within"}, "any": [way, …], "of"?: field, "by"?: [field]}]`. A way is a list of steps `{"kind": int, "way"?: "out" | "in", "of_kind"?: text}`, gone from what is counted; the last ends on the ladder.
  `of` and `by` are as above, but every group is told.
- A **Node** counts once on a step, by however many ways it comes there, and once on each above it: who lives in Turku and works in Oulu is one in Finland.
- It is never told in part: with too much to count it is refused.
- A comparison with a field that is not there holds for none, `ne` neither: «stage is not won» leaves out a deal without a stage. Whoever wants it says «or it is missing».

### What is new

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_changes(after bigint, nodes uuid[], most int, upto bigint DEFAULT NULL) returns TABLE (number bigint, id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz, more boolean, lost boolean)` | API | The **Facts** the caller sees after that number, in order, on these **Nodes** or on all. Then one line with no `id`: `number`, where to go on from; `more`, there is more; `lost`, a part is gone already: read all again. That a **Right** ran out is told to whoever had it, too. `after` NULL: that line alone, to begin from now | |
| `core_changed_nodes(after bigint, most int, till bigint DEFAULT NULL) returns TABLE (upto bigint, nodes uuid[], whole boolean, more boolean)` | Worker | One line: which **Nodes** changed up to `upto`. `whole`: too many to name, wake everybody. `after` NULL: only `upto`, the newest number | |
| `core_number_changes(most int) returns int` | Worker | How many got a number. As many as `most`: call again. -1: another process is at it | |
| `core_changes_lost(after bigint) returns boolean` | inside | Whether a change after that number is gone already | |
| `core_newest_number() returns bigint` | inside | The highest number a change has. 0: none has one | |
| `core_end_changes(most int) returns int` | inside | How many days were taken out. It makes the days that come, too | |
| `core_holders_of(nodes uuid[]) returns (node uuid, holders uuid[])` | inside | What `holders` of each of these **Nodes** must be. `health` compares the two | |

**Worker**: called by the API with `through` = `worker`; else `42501`.

**How far a reader got**, of whoever reads a part at a time and goes on later: in the news, by a clock, in an outside service, in the **Nodes** of a **Kind**.

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_place_of(reader uuid, what text, source uuid DEFAULT NULL, node uuid DEFAULT NULL) returns TABLE (value jsonb, at timestamptz)` | Worker | Where it stands, and when it last said so. No line: it never began. `what`: `changes`, `schedule`, `outside`; which row is whose is told in [reader-places.sql](reader-places.sql) | |
| `core_save_place(reader uuid, what text, source uuid, node uuid, value jsonb) returns void` | Worker | It got as far as this. NULL for `value`: the place is forgotten. The last slot of a clock is moved by `core_queue_run` alone | |
| `core_places_behind() returns TABLE (share uuid, pos bigint)` | Worker | Who had too many runs waiting, and up to which change what begins on their account was queued | |
| `core_due(automation uuid, schedule jsonb) returns TABLE (since timestamptz, slot bigint)` | Worker | Count from `since`; `slot`: the last one queued, or NULL. Another `schedule` than before begins anew | |
| `core_slot_queued(automation uuid, slot bigint) returns void` | inside | This slot of the clock was queued: for `core_queue_run`, in the same write | |
| `core_read_since() returns timestamptz` | inside | No change from before this is read again for an **Automation** | |

### A Site

A guest (`through` `site`) finds and reads by the doors above: `core_find` then looks among what is in the **Site**, and `core_access` judges each. These are besides:

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_site_news() returns TABLE (nodes uuid[], number bigint)` | API | For a guest: what to watch, the **Site**, what is in it and all above that; and the highest number of a change there. Another number than before: look again. No line: they may not see the **Site** | `54000` too much is in it |
| `core_names_linked(nodes uuid[], kind smallint, way text, of_kind text, most int) returns TABLE (node uuid, name text)` | API | For a guest: the bare names at the other end of this link, of **Nodes** of this **Kind** that the maker may show and that do not stay inside. Never an id | `22023` a link of the core, or another `way` |
| `core_site_next() returns TABLE (id uuid)` | API | For the maker of a **Site** at its door: their other **Site** that is to take its place, tied to it by `owned_by`. No line for anybody else |  |
| `core_site_brings(site uuid) returns TABLE (id uuid, goes bigint, stays bigint)` | API | For whoever may change the **Site**: of each thing put in, how many **Nodes** come with it, and how many of those are kept inside. Parts owned by another are not counted | `54000` as above |
| `core_site_lacks(site uuid, ids uuid[]) returns TABLE (id uuid, kept boolean, by text)` | API | For the same: which of these a guest does not get. `kept`: something says that it stays inside, `by` its name. Not `kept`: it was not put in |  |
| `core_note_opened(site uuid, guest uuid, signed_in uuid) returns boolean` | API | Notes that this guest, an **Account** or the **Node** of a link, was there now, over the time before. false: they may not see it, or it is the maker, who is `signed_in` | `42501` not called with `through` = `signin` |
| `core_site_opened(site uuid, most int) returns TABLE (who uuid, at timestamptz)` | API | For the maker of the **Site** alone: who was there and when last, the newest first: an **Account**, or the **Node** of a link. `who` NULL: somebody the maker does not see |  |

