# fact

The **Facts** the **Brain** writes itself, and what each says. Version 2.

- **Concern:** what a **Fact** says that the **Brain** wrote itself.
- **Without it:** whoever reads a history would have to guess what each line in it means.
- **With the others:** [`core/sql`](../../../core/sql/nodes/README.md) writes most of them, [`core/api/steps`](../../../core/api/steps/README.md) `mapped` and [`core/api/runs`](../../../core/api/runs/README.md) `trouble`. Whoever reads the history of a
  **Node** reads them: the pages, [`core/api/nodes`](../../../core/api/nodes/README.md) and every program from outside.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. In tests [`shared/stand`](../../stand/README.md) gives each of them once. Whether a real database writes them so, [its own test](../../../core/sql/create/tests/test_contract_database.py) looks at.

## An Automation closes Anna's task

Anna made a task: write to Boris. When Boris has answered, an **Automation** writes «done» into it. That leaves a line in the history of the task:

```
who      the Account the Automation acts as        columns of the table
when     on Tuesday, 14:02
source   core                                      who may write such a line: the Brain alone
body     {"op": "node.edit", "rev": 2,                                                    the second text of this task
          "cause": {"automation": …, "rev": 2, "item": …, "depth": 1}}                    an Automation did it, in this run
```

Before it stands `node.create`, from Monday, with Anna's name and no `cause`. So Anna sees that the task was not closed by hand, and by what. A program that acts only on what a person meant looks whether `cause` is there.

## The files

- [fact.schema.json](fact.schema.json): **a form for each of these Facts**, and `fact` for any of them.
- [golden/written.json](golden/written.json): **each of them once**, as it is written.
- [golden/refused.json](golden/refused.json): **what is never written**, and why.

## What always holds

- What a person, a program or a **Package** writes as a **Fact**, its **Kind** describes, and it does not stand here. Nobody but the **Brain** writes with one of these sources: the database refuses it.
- A key, a password or a text somebody wrote never stands in one. The text before a change stands beside its **Fact**, for whoever may see the **Node**. `trouble` names no person and no **Group**.
- What has a table of its own is no **Fact** too: how a run went and what a service answered, how far a reader got, a write done once, who has a job, that somebody signed in or out.
- A **Fact** stays as long as its **Node**, and is never written anew. Two things go sooner: what a service sent, after the days of the **Setting** `events_keep_days`; and the text before a change, or the news a **Kind** has, after the days its **Kind** says in `keep`. So a word that goes, or a field that goes or means something else, is a new version, and the move to it turns the old ones. A new word, or a field that may be left out, breaks nobody.

## Doors

A **Fact** here is `{"source", "body"}`. Its id, its time and who wrote it are columns of the table, not part of the body. A `?` may be left out.

| `source` | `op` or `kind` | Beside it | When |
|---|---|---|---|
| `core` | `node.create` | `rev`, `key?`, `within?`, `hand?` | a Node is made |
| `core` | `node.edit` | `rev`, `hand?` | its text is changed. The text before stands beside the Fact, in `before` |
| `core` | `link.add` | `lid`, `kind`, `side`, `until?`, `lapsed?`, `hand?`, `quiet?` | a link is made: one Fact on each Node, with the same `lid`. `quiet`: whoever tied theirs to this **Node** may not change it and is not in every **Group** it is in, or the **Right** was given by an address. Nobody is told of such a Fact, but whoever had a **Right** that it is over |
| `core` | `link.until` | `lid`, `kind`, `side`, `until?`, `lapsed?`, `hand?`, `quiet?` | a link gets another end, or its time is over (`lapsed`) |
| `core` | `link.remove` | `lid`, `kind`, `side`, `hand?`, `quiet?` | a link is taken back |
| `core` | `node.end` | `reason`, `because?` | a Node ends |
| `core` | `node.unend` | `reason`, `because?`, `undoes?`, `hand?` | it comes back |
| `core` | `key.alias` | `key`, `within?` | a second name |
| `core` | `consent.used` | `consent` | a yes to being in a Group was used, once. `consent`: the Fact that said it |
| `core` | `consent.refused` | `consent` | the person said no to it |
| `core` | `group.close`, `group.open` |  | a **Group** is closed, or opened |
| `core` | `erase.asked` | `until` | a person asked to be erased, at this time |
| `core` | `erase.taken_back`, `erase.stopped`, `erase.opened` |  | they changed their mind; or it began, and nothing of theirs runs; or it was given up, and it runs again |
| `core` | `erase.begun` | `nodes`, `groups?`, `went?`, `next?`, `said?`, `words?` | from here there is no way back. `nodes`: how many went so far; `groups`: those that go with them; the rest says where it goes on |
| `core` | `erase.done` | `nodes?` | the person is erased, and so many **Nodes** went with them |
| `core` | `erase.removed` |  | an erase took Facts out of a Node that stays: whoever keeps a copy reads it again |
| `setting` | `setting` | `key`, `value?`, `for?` | a Setting. Without `value` the usual one holds again. `for`: a limit for this **Account** or **Group** alone, in the **Group** the Fact is on |
| `sign` | `signed-act` | `hash`, `act`, `ops`, `result`, `relayed_by` | an act signed with one's own key |
| `confirm` | `confirm` | `choice`, `rev`, `approves` | a person pressed an answer on the confirm page. `approves`: the very text they were shown |
| `install:<package>` | `asked` | `who`, `version?` | who asked for this version of a **Package**, on the **Package** at this **Group**; without `version` it was taken out. The **Fact** itself is signed by the **Brain** |
| `install:<package>` | `left` | `kinds` | what becomes of the **Nodes** of the **Kinds** that a **Package** drops |
| `switch` | `automation switched` | `automation`, `runs`, `who` | a Keeper switched an Automation on or off for a Group |
| `turn` | `turned` | `said`, `at`, `why?` | the Worker brought a Node to a new form, moved it or ended it; or left it, and `why` says so. `said`, `at`: what asked for it, the Kind and its revision, or the Package and its Fact |
| `turn` | `all turned` | `at` | all Nodes of a Kind were gone through |
| `turn` | `given to everyone` | `of`, `after?` or `done?` | how far the **Worker** got in giving every **Account** what **Packages** declare for it, on «all». `of`: what is declared, hashed; `after`: the last **Account** |
| `signin` | `declared` | `key` | this **Node** was made for a new **Account** because a **Package** declares it, and not by the person |
| `broker:<name of the Connection>` | `mapped` | `mapping`, `request_id`, `fields`, `skipped?`, `grant?` | what a Mapping keeps of one thing it read, when its Step writes Facts |
| `worker` | `trouble` | `what`, `since`, `count?`, `names?` | the Worker says on «all» what no run can tell. Once a day at most for each `what` |

Why a **Node** ended or came back is one word, `reason`. A person or a program may say one of their own; these the Brain writes:

| `reason` | When |
|---|---|
| `person` | somebody ended it or brought it back, and gave no other word |
| `answered`, `too_late` | what waited for a person was answered, or its time was over |
| `owner` | all that owned it ended, or one of them came back |
| `no_keeper` | this **Group** came back, or the one around it, and nobody keeps it. `because`: that return |
| `install` | an install took it away or brought it back |
| `rested` | it was at its last stage for as many days as its **Kind** says |
| `unnamed` | no **Node** named it for as many days as its **Kind** says: a picture that nobody shows |
| `gone` | its **Package** dropped the **Kind**, and the **Group** decided that its **Nodes** go. `because`: that decision |
| `revoked` | a **Grant** was taken back |
| `erase` | the erase of its person began, or was given up |
| `account` | the person, or a **Keeper** of the whole **Brain**, ended their **Account** |
| `way_ended`, `let_in_no_more` | a program: the way its person signed in by ended, or the person lets it in no more |
| `came`, `nothing_waits` | an **Account** that waited for an address: its person came, or nothing waits for them any more |

At a sign-in, on the **Account**, with the source `signin` and the word in `did`:

| `did` | Beside it | When |
|---|---|---|
| `address_proved` | `service`, `address` | a service proved another address |
| `came_from` | `page` | the page they began at, the first time |
| `signin_added` | `service` | one more way to sign in |
| `signin_ended` | `service` | one way to sign in less |
| `link_made` | `until` | the machine made a link for somebody who was here before |
| `code_approved` | `until` | another device was let in |
| `key_made` | `key`, `kind`, `for`, `until` | a key was made; never the key itself, only its id |
| `key_taken_back` | `key` | a key was taken back |
| `program_let_in` | `program`, `name`, `home` | a program was let in; `home` is the host its key goes to, and is kept nowhere else |
| `not_erased` | `why` | an erase was refused |

**`hand`** is added by the database, and says by whose hand a Node or a link was written, or a Node brought back: `press`, the person in the browser; `job`, whoever does this very job; `grant`, an **Automation** by the **Grant** `grant` of the person `for`. Without it: none of these. Of a link it stands only on the **Node** the link goes out from (`side` is `src`): who sees only the other one does not learn it.

**`cause`** is added by the database to whatever an **Automation** or a job writes. For an **Automation**: `{"automation", "rev", "item", "depth", "event"?, "chain"?}`. `item` is the run, `event` the
**Fact** that began it. For a job: `{"session"}`. A **Fact** without `cause` was written by a person or a program at their own word: who asks whether a person meant it looks at that.
