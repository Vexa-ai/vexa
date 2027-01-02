# tables

What the **Brain** remembers, and where it stands: twelve tables, all in one file, [tables.sql](tables.sql).

- **Concern:** to give everything the **Brain** remembers its place.
- **Without it:** nothing could be kept, and every other folder here would have nothing to read or write.
- **With the others:** a new row takes its id and who writes it from [nodes](../nodes/README.md), which also reads its text. Which rows somebody gets, [access](../access/README.md) says. All other folders of `core/sql` read and write here.
- **Tried alone:** not yet. It takes those few things from `nodes`, and `nodes` and `access` take from each other, so the three are loaded together ([order](../create/order)). On that database, still empty, [tests/foreign_links.py](tests/foreign_links.py)
  asks whether every id that leads to another row is held, and what goes with that row. Nothing stands in for anybody.

Each folder and each file has one concern, and each rule stands once: [how it is written](../../../README.md#how-it-is-written).

## Three tables hold what people know

```
        node                      link                         node
   ┌────────────────┐      ┌─────────────────┐       ┌─────────────────────┐
   │ task: the fair │ <─── │ is a part of    │ <──── │ task: call Boris    │
   └────────────────┘      └─────────────────┘       └──────────┬──────────┘
                                                                │
                                      fact   Anna made it, on Monday
                                      fact   Anna changed the text, on Tuesday; before that it was «write to Boris»
```

- **`node`** is anything there is: a person, a **Group**, a meeting, a task. A new sort of thing needs no new table, only another word in `kind`.
- **`link`** ties two of them: Anna may change what is in a **Group**, a meeting lies in a **Collection**, one task answers another.
- **`fact`** is what happened: who, when, and what the text was before. Facts are only added, so nothing anybody wrote is lost by a change.

If only these three were left, nothing people wrote would be missing.

## Nine tables help

| Table | What it is for | If it were not there |
|---|---|---|
| `inside` | what lies in which **Collection**, at any depth. Made from `link` | each look into a **Collection** would climb through all that lie in it |
| `done` | the answers of the last days | a request sent twice, because the line broke, would be done twice |
| `mark` | what one write notes for itself while it runs | an erase could not be told from any other delete |
| `change` | the news: which **Fact** is new | a page and an **Automation** would have to ask again and again |
| `cursor` | how far somebody has read: the news, a calendar, a job; and when a guest was last at a **Site** | after a restart everything would begin from the start |
| `run` | each time an **Automation** works, and how it ended | nobody would know what is waiting, or what failed |
| `session` | what an agent has open, and the job it has taken | two agents would take the same job |
| `usage` | how much was used of what has a limit | no limit could be kept |
| `pass` | how somebody gets in: ways in, what programs were let do, codes, logins that were ended | nobody could sign in |

## What always holds

- Every table says above itself what it is, who writes it, and how long a row stays. What people know stays. Everything else goes after some days, or together with the **Node** it belongs to.
- An id of another row is held by the database: it cannot lead to something that is gone. The few that are not held say so beside them.
- No table is made anywhere else.

## How a Node is found by its words

A search would be slow if it read every text. So for each **Node** the database keeps a list of its words, in the index `node_find`. [search-words.sql](search-words.sql) says which words those are:

- the words of the text: «Call Boris» gives `call` and `boris`;
- each short field with its value, as one word: `#kind:Task`.

Each word is kept as a number, because numbers are smaller and faster to compare. Two words can have the same number, though that is rare. So the list only says where to look, and the text itself is read before anything is shown.

## The files

- [tables.sql](tables.sql): the twelve tables. Read this one first.
- [indexes.sql](indexes.sql): what makes them fast, table by table. It changes no answer, only how soon it comes.
- [search-words.sql](search-words.sql): by which words a **Node** is found. It also brings `pg_trgm`, the one extension: names that are nearly alike (`node_like`).

## Doors

For whoever writes code that searches.

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_words_of(body text) returns bigint[]` | API | The words of a text and its short fields, as sorted numbers. Never NULL | |
| `core_word_of(field text, value jsonb) returns bigint` | inside | One field with its value, as the same number. NULL when the list cannot have it, because it is too long or no text and no number: then the **Node** itself is asked | |
