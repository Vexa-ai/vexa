# nodes

Reading and writing **Nodes**: everything the **Brain** holds is read here, and everything people and programs write goes through here.

- **Concern:** the one way from whoever acts to the **Nodes**.
- **Without it:** each folder would ask the database in words of its own. A request sent twice would be done twice, and a **Tool** that can never work would be found out only when somebody needs it.
- **With the others:** it asks the database by [request](../request/README.md), [language](../language/README.md) whether a text could work, [keys](../keys/README.md) to close the place where a list goes on, and
  [changes](../changes/README.md) when to forget what it remembered. Every folder after it asks it, by the [Doors](#doors).
- **Tried alone:** yes, without a database and a network. The database is the stand-in of its [contract](../../../shared/contracts/database/README.md), to which [stand_in.py](tests/stand_in.py) says what this folder finds there;
  the folders it leans on are the real ones. What [its tests](#its-tests) try stands below; `find`, `bytes`, `whoami`, `offered` and `rights` have none of their own.

## Anna gives a task to Boris

Anna has the task open, writes Boris's name into it and lets Boris see it. The page sends both as one write:

```
1  what is asked is read            two operations. A misspelt field is refused at once                      write, asked
2  was it done already?             no. Sent twice because the line broke, it is still done once             once
3  the task gets the new text       unless somebody changed it since Anna opened it                          operations, patch
4  could the text work?             a Tool that never could is refused now, and not when somebody needs it   wrong
5  Boris gets a Right to see it     the database decides whether Anna may give it                            operations
6  it counts against Anna's limits  and the answer is kept, for a second time                                write, once
```

All of it is one write. When Anna may not give that **Right**, the new text is not kept either.

Who may see or change what, the database alone decides, each time. This folder asks it in Anna's name, and puts its answer into words.

## The files

Read these three with care:

- [write.py](write.py): **the one door for every write**, for one thing or for many together.
- [operations.py](operations.py): **what can be done**: make, change, link, end, bring back, share, invite, accept and so on. People, **Tools** and **Automations** have the same list.
- [wrong.py](wrong.py): **what is refused when it is written**: a **Tool** or an **Automation** that could never work, a page that would tell a stranger who opened it, a **Tool** by which others would give away what is theirs. The pages of a **Site** too.

Reading:

- [read.py](read.py): **opening Nodes**, one or many, and an earlier text.
- [find.py](find.py): **finding**, by words, by a condition, by where it lies, by what it is linked to. And **people**, by name, picture and address.
- [walk.py](walk.py): **going along the links**, up to five steps.
- [count.py](count.py): **how many, and how much together**. Large counts have only a part of the connections to the database, and one person never all of that part.
- [own_collection.py](own_collection.py): **my Group's own** of a **Collection** that each **Group** has for itself.
- [offered.py](offered.py): **what waits for my yes**: into which **Groups** others ask me.
- [rights.py](rights.py): **all that I gave to others**, so that I can take it back.
- [whoami.py](whoami.py): **who am I**, and in which **Groups**.
- [bytes.py](bytes.py): **files**.
- [picture.py](picture.py): **a picture from the internet**, read once and kept here.

Three things that may wait for a person:

- [packages.py](packages.py): **putting Packages in**, updating them and taking them out. It shows first what would change.
- [end_account.py](end_account.py): **an Account ends, and what the person wrote stays**: they leave, or a **Keeper** of the whole **Brain** ends it.
- [change_setting.py](change_setting.py): **an agent reads the Settings and asks to change one**. Its person says yes first.
- [yes.py](yes.py): **what waits for a person's yes**, when a program may not do it by itself.

And what the others stand on:

- [form.py](form.py): **a Node as it is given**, the same whoever reads it, and the place where a long list goes on.
- [size.py](size.py): **no answer is longer than was asked for**. What does not fit is named, and never cut in silence.
- [asked.py](asked.py): **how a field of a request is read**.
- [once.py](once.py): **a request sent twice is done once**, and a write that met another one is begun again.
- [patch.py](patch.py): **changing some words** in a text, and nothing else in it.
- [settings.py](settings.py): **what the Keepers set**: reading it, setting it, and what the API itself goes by.
- [link_kinds.py](link_kinds.py): **the names of the links**. The database has numbers.
- [in_force.py](in_force.py): **which Packages are in force** for somebody, and what the installed ones declared, remembered until it changes: it is asked for all the time.

## What always holds

- What is not there and what one may not see are one answer. Only whoever had a **Right** that ended hears that, and when.
- What one caller sees is never remembered. Only what everybody sees is, and the **Settings**.
- A new value of a **Setting** counts everywhere without a start: at once in the database, in every process of the API and in the agent within 5 seconds, mostly in less than one, and in the **Broker** within 10. A **Job** that is under way goes on by what it was told when it was taken.
- A **Node** is changed only by whoever says which version they read. So nobody writes over what they have not seen.
- A write is done whole or not at all. When two meet, it begins again, 5 times at the most.
- Who gave a **Right** by an address reads that address in the list, and never whose **Account** it is. So does whoever else may change the **Node**. Whoever shares or invites is not told whether the address is known here.
- A file is a download, but for plain pictures. Whatever it says it is, it never runs as a page of ours.
- A key that only looks writes nothing. For a yes it is the API that keeps the question, as `asks`, which may make this one **Node** and nothing else.

## Doors

This is for whoever writes code that calls these functions. `caller` is the `Caller` of [request](../request/README.md), `base` the open write that `as_caller` gave.

- `within` is a **Group** or a **Collection**; in the JSON of a request the field is `in`.
- `most` is how many at the most, up to the **Setting** `page_most`. `after` is what the last answer said as `next`: it holds for this caller and this question, for a day. A page may be shorter than `most`: only `next` says whether there is more.
- Any door may refuse with 400 `invalid`, which says the field and what was expected; 401 `sign_in`; 409 `which_group`, with `groups`, when one works in several; 413 `too_big`; 503 `busy`. Where one does not see the **Node** it is 404 `not_found`; where one sees it and may not do this, 403 `not_allowed`.

**A Node as it is given.** What has no `?` is always there.

```
{id, kind, rev, owner, by, at, may_change, may_share, trusted, inside_only?, stands_in?, ended?, body?, facts?, links?, rights?, next?, left_out?}
  may_share      whoever asks may let it lie in one more Group, as far as the Group it stands in says; the other Group is asked when it is done
  trusted        a Keeper of «all» wrote the text there is now, and no Automation
  inside_only    true: it goes out by no Site, and nothing that lies in it does. Left out when it is not marked so. An edit puts it on, and takes it off
  stands_in      the one Group it stands in. Left out when one is not in that Group: it is shared from there, and one knows nothing of it
  facts          [{id, by, at, source, body}]                                          the newest first
  links          [{id, kind, way, by, at, readable, until?, ended?, body?}]            id: the other end. way: out or in. body: the fields of it that were asked for, where readable
  rights         [{holder, kind, readable}]                                            kind: see, change or keep. Of a Group: who has a Right in it
  next           {facts?, links?, rights?}                                             the place to read on from
  left_out       [{name, bytes, fields?}]                                              what did not fit, how long it is, and each field of a body
```

`readable` false: one may not open the holder.

The `kind` of a link is its name: a **Right** of an **Account** or a **Group** in a **Group** is `see`, `change` or `keep`, a limit there `at_most_nothing`, `at_most_see` or `at_most_change`; `lies_in`: a **Node** lies in one more **Group**; `in`: it lies in a **Collection**; `owned_by`; `shown_in`, from a **Node** to the **Site** it was put into ([guests](../guests/README.md)); or one that a **Package** declared.

**Reading**

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `read.get_node` | `caller, id, wants=None` | the **Node** | |
| `read.get_node_by_name` | `caller, key, within=None, wants=None, or_none=None`. Without `within`: mine, then my **Groups**, then «all» | the **Node**. With `or_none`, None where there is none or the caller may not see it, and no 404 | 409 `which_group`: two of my **Groups** mean different ones |
| `read.get_nodes` | `caller, ids, wants=None`, 1000 at the most | `{nodes, missing, unread}`, in the order asked. `missing`: not there or not seen. `unread`: did not fit | |
| `read.leads_to` | `caller, id, body, name` | the ids a **Node** leads to by this name: what stands in its field so called, else the other ends of its links of this kind. What a job follows is asked so by everybody | 409 `refused`: more than can be read |
| `read.get_text_at` | `caller, id, rev` | `{id, rev, by, at, body}`, for whoever may `recall` it | 410 `not_kept` |
| `read.trusted` | `caller, node, group=None` | whether a **Keeper** of «all», or of that **Group**, wrote the text there is now, and no **Automation**. It says who wrote, and gives nothing | |
| `find.find` | `caller, kind, words, where, within, right_of, linked, order="new", ended=False, fields, after, most=50, links, count=False, bytes`, all but `caller` by name and any left out. `where`: a condition of [language](../language/README.md). `right_of`: `me`, or a **Group** of mine. `linked`: below. `order`: `new`, `changed` or `record.<field>`, with `-` in front the other way round. `links`: each comes with a page of its links, as `wants.links` below has it, without `after`. `count`: how many there are in all, not together with `ended` or `right_of` | `{nodes, next?, total?, unread?}`. `total` is left out where there are more than one question may read. A page may hold fewer than `most`, even none, and still have a `next` | |
| `walk.walk` | `caller, node, kind, depth=1, way="out", fields, after, most=50, bytes` | `{nodes: [{path: [id], …}], next?, unread?}`, only through **Nodes** one sees | |
| `count.tally` | `caller, where, by=None, bucket=None, of=None`. `where`: `{kind, words, where, within, linked}` as in `find`. `by`: one or two fields. `bucket`: `{time, every, from, to}`, every `hour`, `day`, `week` or `month`. `of`: the field whose numbers are added. A field is `record.<name>` | `{buckets: [{at, n, value?, groups?: [{values, n, value?}], other?}], counted, skipped?, partial}`. `value`: the sum, a text of digits. `skipped`: so many have no number there. `partial`: there are more than one question may read | 400 `invalid`, with `wrong` |
| `count.by_ladder` | `caller, ladder, counts`. `ladder`: `{kind, link, fields?, under?}`. `counts`, 1 to 5: `{where: {kind, words, where, within}, any: [way], of?, by?}`; a way is 1 to 3 steps `{kind, way?, of_kind?}` from what is counted, the last ends on the ladder | `{steps: [{id, up, body, n, groups}]}`: what hangs on each step, all below it counted in. Told more closely in [core/sql/reading](../../sql/reading/README.md) | 413 `too_big`; 503 `busy`, when too many such counts are going on and no turn came |
| `find.people` | `caller, ids=None, group=None, after=None, most=100`, `ids` or `group` | `{people: [{id, name?, picture?, address?}], next?}`: the people whose **Node** I see, the newest first. `group`: who was let into this one. `ids`: only these, all at once; whom I do not see is left out. `next`: said as `after` it gives the next page | 404 `not_found`, no such `group`; 413 `too_big` |
| `offered.waiting` | `caller` | `{waiting: [{node, kind, title?, gives, by: {id, name?, picture?, address?}, until?, at}]}`: `gives`: `see`, `change`, `keep`. My yes and no: `accept` and `decline`, below | 404 `not_found`, not by my own hand |
| `rights.rights_given` | `caller, after=None, most=100` | `{rights, next?}`: what I and my programs gave and has not ended. `program`: which of them gave it. `readable`: I still see the **Node** | |
| `whoami.who_am_i` | `caller` | `{account: {id, body, rev, address?}, groups: [{id, name?, closed, body, keeper, for_work}], keeps_all, group, works_in, fresh, runs_others, acts_for?, grant?}`. `address`: the one I proved. `runs_others`: a page that somebody else made runs its script for me. `group`: the one I work in now, null when there are several, none was said, and my person chose none for this program. `works_in`: the ids of those I may be asked to choose from. `groups`: those I see, a program those that it sees, but for «all» and the two where the **Broker** reads what is mine. `name`: unless it has none. `closed`: no **Right** comes into it from the **Group** around. `for_work`: people work in it, or in one that stands in it; false for the **Group** of the **Keepers** of another, for one that a **Package** brought, and for the one a person has for themselves. A program does not see the text of its own **Account**: `body` and `rev` are null then, and `acts_for` says whose it is | |
| `bytes.get_bytes`, `bytes.SHOWN` | `caller, id` | a `Page`; the types of picture that are shown and no download | |
| `bytes.get_page_file` | `id` | a `Page`: a file that a **Package** for everybody brings, of the panel or of a host of its own. For everybody, who are not signed in too | 404 every other **Node**, and one whose text is not as it was installed |
| `form.read_lines` | `base, ids, wants` | `{id: Line}`, inside an open write | |
| `form.read_for_answer` | `base, ids, wants, most=250_000` in bytes | `({id: Line}, [id])`: the second are there and were not read any more | |
| `form.read_longer` | `caller, ids, wants, longest` in bytes, outside every transaction | the same for a longer answer, once there is room in memory for it | 503 `busy` |
| `size.part_of` | `text, begin, most` in bytes | as much of the text, from this letter on, as fits | |
| `size.fit` | `answer, most` in bytes | the same, with `left_out` and `unread` | |
| `size.bytes_of`, `read.MOST` | a value | how many bytes it takes in an answer; how many **Nodes** are read at once | |

`wants` is `{pieces, fields, bytes, facts, links, rights}`, any left out. `pieces`: some of `body`, `facts`, `links`, `rights`. `fields`: of the body; an empty list asks for none. `bytes`: the longest answer. `facts`:
`{most, after, kinds}`, `links`: `{most, after, kind, ended, kinds, fields}`, `rights`: `{most, after}`. `after` goes on in one **Node** alone.

`linked` finds what is linked to something: `[{to: [id], steps: [{kind, way?, upto?, of_kind?}]}]`. Whom do we know in Finland? `kind` is `Person`, and `linked` is
`[{"to": ["<Finland>"], "steps": [{"kind": "works_at"}, {"kind": "within", "upto": 5}]}]`: a person works at a company, and that lies in Finland, or in a city that does. The steps are said from the **Node** that is found, 1 to 3 of them.
`way` is `out` when left out, `in` goes against the link; `upto`, 1 to 5, is the same link so many times at the most, 1 when left out; `of_kind`: of this **Kind** is the **Node** at the end of the step, any when left out. `to` names 1 to 20 **Nodes**, and one of them is enough; of up to 3 ways each must be there.
Where one of several ways is enough, `{any: [way, way]}`, up to 3, stands in the place of a way: who is in Finland, or works for a company there, is
`[{"any": [{"to": ["<Finland>"], "steps": [{"kind": "lives_in"}, {"kind": "within", "upto": 5}]}, {"to": ["<Finland>"], "steps": [{"kind": "works_at"}, {"kind": "within", "upto": 5}]}]}]`. No `any` stands in another, and whoever is found by both comes once.
Only links that **Packages** declared: for a **Collection** there is `in`, for a **Right** `right_of`. What the caller does not see, or what has ended, leads nowhere. A step that leads to more **Nodes** than the **Setting** `links_look_most` is refused, 413. Counted are only one's own, so what strangers tie to the same Finland holds nobody up and is told to nobody.

**Writing**

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `write.write` | `caller, ops, request=None, try_only=False, sent=None, first=None, last=None`, below | `{results, again?, already?, tried?}`. `again`: this very request was done before. `already`: a **Node** was there at the name, and nothing was written. `tried`: all was judged and taken back | as each operation; 409 `request_reused`: the number came with other words; 429 `limit`; 422 `could_not_work`, `not_safe`, with `wrong: [{where, why}]` |
| `own_collection.own_of` | an open write, `collection`; `make=False` | my **Group**'s own of it, or itself, or None when there is none yet |
| `end_account.who_could_keep` | `caller, person=None`: themselves | `{person, groups: [{id, could_keep: [id]}], names: {id: name}}`: who could keep each **Group** that needs another **Keeper** first, one that was deleted too. Nobody: then it needs none. `names`: for the person themselves alone | 404 `not_found`: neither the person nor a **Keeper** of the **Brain** |
| `end_account.end` | `caller, person=None, keepers=None`: `{Group: who keeps it from now on}` | `{person, ended: true}` | 403 `sign_in_again`; 409 `last_keeper`: a **Group** still needs one |
| `end_account.keepers_of` | what a request says of who keeps which **Group** | `{Group: who}` | 400 `invalid` |
| `operations.There` | `answer`: which **Node** it is | raised inside a write: what was to be made is there, so all of it is taken back, and this is the answer | |
| `picture.read_from` | `address` | the fields of a **Node** that holds the picture there: `content`, `encoding`, `content_type`, `size`, `sha256` | 400 `not_public`; 400 `invalid`: no picture; 413 `too_big`; 503 `no_answer` |
| `bytes.fields_of` | `content: bytes, type` | the same fields, for any bytes | |
| `bytes.put_bytes` | `caller, id, content: bytes, type, request=None, try_only=False`; `id` None makes a new **Node** of the **Kind** `File` | `{id, rev, size, sha256, again?, tried?}` | 409 `changed`, `request_reused` |

`ops` is a list of `{op, …}` with the fields the operation takes, below. `as` gives a new **Node** a name, and a later operation says `$name` instead of its id. Inside a text `$name` is a text, unless a Step says it: then it is `Made`. `request` is the number of the request, 8 to 128 of `A-Z a-z 0-9 . _ : -`:
it alone makes a write safe to send again. Only folders of the API give the last three: `sent` is what the number stands for, as a hash, when it is more than `ops`; `first(base)` and `last(base, results)` stand in the very same
write, so when one refuses, nothing is written.

| `op` | Takes | Gives | Refuses besides |
|---|---|---|---|
| `make` | `body`, with its `kind`; `key`, a name; `within`; `back`: one that has ended comes back | `{id, rev, already?}` | 409 `refused`: it does not fit its **Kind** |
| `edit` | `id`, `rev`, and `inside_only`, true or false, or `change`, or both: `{body}`, or some of `{fields, without, places}`. `places`: `[{path, old, new}]`, where `old` stands exactly once | `{id, rev, already?, not_reached?}`. `not_reached`: the mark is on, but so many **Nodes** in it somebody else alone may change, and it does not hold for them | 409 `changed`, with `rev`; 409 `not_there`, with `path`; 409 `refused` |
| `link` | `src`, `dst`, `kind`; for a **Right** `until` | `{src, dst, kind, until?, already?}`. Given again, a **Right** gets longer and never shorter | |
| `unlink` | `src`, `dst`, `kind` | the same three | |
| `add_fact` | `node`, `body`, `source` | `{id, node}` | |
| `add_name` | `node`, `key`, `within` | `{node, key}` | 409 `taken` |
| `end`, `bring_back` | `id`, `why`, one word | `{id, already?, stayed?}`. `stayed`: so many belong to what ended, and live on, for the caller may not end them; or so many **Groups**, in the one that came back or belonging to it, stay ended, for nobody keeps them | |
| `invite` | `group`; `who`, an **Account** or an address, myself to ask to be let in; `until`; `gives`: `see`, `change` or `keep` | `{group, until}` | |
| `leave` | `group` | `{group}` | 409 `last_keeper` |
| `close` | `group`; `closed`, false to open it | `{group, closed}` | 409 `last_keeper` |
| `accept`, `decline` | `node`: the **Group** I am asked into; for `accept` also one I keep, to bring in who was asked and has said yes | `{node, already?}`; `{node}` | 404 `not_found`: nothing waits |

Whoever makes a **Group** keeps it from that write on. Everybody after them comes in by `invite` and `accept`.

`invite` is counted even when it is refused, or one address after another could be tried for nothing.
A guest invites one and the same person or address into at most as many **Groups** as the **Setting** `asks_of_a_stranger` says, and at 0 nobody: 403 `not_allowed`.

**Packages.** The request, the answer and the refusals are those of the contract [package](../../../shared/contracts/package/README.md).

| Door | Takes | Gives |
|---|---|---|
| `packages.install` | `caller, packages, group="all", in_force, seen, only_these, decided, try_only, request, first`. With `in_force`, names: what is in force? With `try_only`: what would change? With `seen` or `only_these`: put it in | the answer to that one question. A key that only looks and gives `seen` gets `{seen, waits, confirm}`: a person says yes first, and the same request again says how it stands |
| `in_force.packages_of` | `caller, groups` | of each **Package** the version nearest to somebody in these **Groups**: rows of `package`, `name`, `version` |
| `in_force.declared`, `in_force.declared_by` | | what the installed **Packages** said for the whole **Brain**, and which said it. When it cannot be read it is 503, and never «nothing» |

**A person's yes.** [server/confirm.py](../server/confirm.py) shows it and takes the press.

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `yes.ask` | `caller, request, what, does, sent`: the number; `install` or a **Tool**; what that door is called with; the hash the number stands for | `{waits: id, confirm: address}` | 409 `does_not_fit`: this **Brain** has no confirm page |
| `yes.how_it_stands` | `caller, request, sent` | the same while nobody pressed; `{done}`, the answer, after a yes; None: never asked | 403 `said_no`; 410 `too_late`; 409 `request_reused`, `already_done` |
| `yes.what_waits` | `caller, id` | `{id, rev, hash, what, does, request, until, asked_by}` | 410 `too_late`; 409 `already_done` |
| `yes.who_asks` | `caller, waiting` | the name of the program that asks; None when it is none of theirs that is still let in | |
| `yes.note`, `yes.say_no` | `base, waiting, choice`; `caller, waiting` | nothing. With a yes, `note` is the `first` of the write it allows, so both stand or neither | another text by now, or a second time |

**Settings and small things**

| Door | Takes | Gives |
|---|---|---|
| `settings.get_settings` | `caller, at=None`: a **Group**, or «all» | `{settings: [{key, value, usual, type, least?, most?, says, own_value, is_limit, risks, set_at?, set_by?, set_when?}], limits: [{what, most, used, until?}]}`. Without `at` only the limits: how much of mine I have used |
| `settings.set_setting` | `caller, key, value, at, take_back, whom`; `value` null is «no limit»; `whom`: a limit for this one in the **Group** `at` | `{key, at, value?, counts_within_seconds}`: 5, and 10 for one that the **Broker** holds to |
| `change_setting.read` | `caller, at=None`: a **Group**, `all`, or the person themselves | `{at, settings}`, those of `get_settings` |
| `change_setting.look` | `caller, asked`: `{key, value or take_back, at?, for?}` | `Now(at, value, usual, says, risks, set_at)`: how it stands before the change. It refuses what the person could not set either |
| `change_setting.make` | `caller, asked, request, sent, seen, first` | `{key, at, was, value?}`. With `seen` and `first`, from the page of the yes: 409 `changed` when somebody set it meanwhile |
| `change_setting.is_there` | `now, asked` | whether nothing would change |
| `settings.lines`, `settings.put`, `settings.forget` | an open write | for `change_setting`: reading them, setting one, and that a new value holds from the next write on |
| `settings.FOR_THE_BROKER` | | the names of those that the **Broker** holds to |
| `settings.heard` | `nodes` or `None` | for the [listener](../changes/README.md), in every process: a **Setting** may be another now, so they are asked for anew |
| `settings.values_for` | `caller` | `{key: value}` as they hold in the **Group** the caller says they work in, if they see it; else for the whole **Brain** |
| `settings.values`, `settings.value_of` | `at=None, fresh=False`; `key, at=None` | for the API itself: all of them; one of them, a few seconds old at the most. Whoever needs one inside a write asks before it begins. Of many who need the same at once one asks the database, and the others wait for its answer |
| `link_kinds.names`; `link_kinds.IN` | `fresh=False` | `{number: name}` of every kind of link; the number of «in a **Collection**» |
| `patch.replace` | `body, place`: `{path, old, new}` | puts one passage into the body itself; 409 `not_there` when `old` does not stand there just once |
| `asked.id_of`, `asked.ids_of`, `asked.whole`, `asked.refuse` | a value and its name | the id; a list of them; the whole number; the refusal for a wrong field |
| `form.NOT_FOUND` | | the one sentence for a **Node** that is not there and for one that may not be seen, so nobody tells them apart |
| `once.once` | `caller, do, request=None, sent=None`; `do(base, turn)` gives a list of answers | for a write that does not go through `write`: `{results, again?}`. Done once for one number, and begun again when it met another write |
| `once.number_of`, `once.hash_of`, `once.answered` | | the number of a request, what it stands for, and the answer it had |

What each **Setting** means stands in [settings.sql](../../sql/nodes/settings.sql).

## Its tests

Each runs by itself, from the folder `brain`: `python3 -m unittest core.api.nodes.tests.test_once`.

- [test_once.py](tests/test_once.py), [test_operations.py](tests/test_operations.py), [test_patch.py](tests/test_patch.py): sent twice it is written once; nobody writes over another; a change of some words leaves the rest.
- [test_known_fields.py](tests/test_known_fields.py), [test_walk.py](tests/test_walk.py): a misspelt field is refused before anything is asked; a walk does not go on from what one may not see.
- [test_unread.py](tests/test_unread.py): a full answer names every **Node** it does not hold.
- [test_wrong.py](tests/test_wrong.py): a page that loads from outside, and a **Tool** that could not work, are refused.
- [test_count.py](tests/test_count.py): one person never has all the places for large counts, and each place is given back.
- [test_kept_settings.py](tests/test_kept_settings.py): of many who need the **Settings** at once one asks, nobody waits for ever, and none has what stood there before a change.
- [test_change_setting.py](tests/test_change_setting.py): the yes to a new value of a **Setting** holds for the old one that was seen.
- [test_yes.py](tests/test_yes.py), [test_packages.py](tests/test_packages.py): a yes and what it allows are one write; an install sent twice is done once, and a look leaves nothing.
- [test_picture.py](tests/test_picture.py): what is kept as a picture is one, whatever the site says of it.
- [stand_in.py](tests/stand_in.py): what the stand-in of the database is told here.
