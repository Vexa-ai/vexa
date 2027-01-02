# create

How a database comes to be: made new, or brought to a newer form.

- **Concern:** to make one database out of all these files.
- **Without it:** there would be files and no database, and nothing would say what the API may call.
- **With the others:** it loads every folder of `core/sql`, and none of them knows it. What the API may do it takes from the pages of the folders. [shared/deploy](../../../shared/deploy/README.md) starts it, with the image, and so does every test that needs a database.
- **Tried alone:** whether the list is whole is asked without a database ([commands](#doors)). The rest needs a real one with all folders in it ([tests](tests/README.md)): to put them together is its concern, so nothing can stand in for them.

## Dana puts up a new Brain

Dana says one thing, the address `dana@example.test`, and starts it:

```
1  who may connect             the API and the report, each with its own login. Neither of them owns anything              database-users.sql
2  the folders of core/sql     every file, in the order that is written down                                              order
3  what the API may do         until here nothing                                                                         api-may-call.sql
4  the first Nodes             the Group «all», the Accounts of the Brain, and an Account that waits for this address     first-account.sql
```

It is all of this or nothing. Nobody can get in but who proves the address: Dana signs in, and from then on keeps the **Brain**. Everything else comes with **Packages**.

## A year later, a newer version

By then people use this **Brain**, and it cannot be made anew. It takes only what changed since, one step after another, and what people wrote stays: [upgrades/](upgrades/README.md).

## The files

Read these two with care:

- [api-may-call.sql](api-may-call.sql): **what the API may do**. The last file, and the only one that lets the API do anything.
- [database-users.sql](database-users.sql): **who may connect**, how long they may work, and who owns what. Said again at every start.

The others:

- [create](create): **the command** that makes the database.
- [to_this_version.py](to_this_version.py): **what a start of the image does to a database**: an empty one is made, an older one is taken through the steps it lacks, any other is refused.
- [order](order): **in which order** the files are loaded. A folder that adds or takes out a file says so there.
- [brains-own-facts.sql](brains-own-facts.sql): **who writes in the Brain's own name**: a **Fact** such as «Anna wrote this» comes from three functions and from nobody else.
- [first-account.sql](first-account.sql): **the first Nodes**. Run once, in a new **Brain** alone.
- [upgrades/](upgrades/README.md): **how a Brain that people use gets a newer form**.
- [tests/](tests/README.md): three things that must hold in a real database.

## What always holds

- What the files make and what the steps lead to is one and the same form. A **Brain** does not start when they differ.
- A database never goes back to an earlier step. The way back from a bad step is one more step.
- Nobody but the owner of the database can write a **Fact** in the **Brain**'s own name, and after the last file the owner can do it only through the functions named here.
- No password stands in a file: [to_this_version.py](to_this_version.py) gives the users those that the settings of the start name, once the database is made.

## Doors

For whoever makes a database or writes code that asks which form it has.

| Door | Who | Gives |
|---|---|---|
| `core_form() returns TABLE (name text, step int, files text, oldest_api int)` | API | Which form this database has, one row. `name`: the form, `groups`; `step`: the last step that was taken; `files`: the hash of the files it was made from; `oldest_api`: the oldest step whose API still runs on it. Written by `create` and by each step as its last act: no table remembers it. It is asked before anybody is said to be calling, and refuses nobody |

Commands. All read `order`; `PSQL` is the psql to use when it is not the one on the PATH.

| Command | What it does |
|---|---|
| `create/create <empty database>` | makes the database whole, with its first Nodes. `FIRST_KEEPER_EMAIL`: whoever proves this address first keeps the Brain. In one transaction: all of it or nothing |
| `create/create --to <folder> <empty database>` | only down to the end of this folder of `order`, and no first Nodes but «all» and the two Accounts of the Brain: so that a folder is tried alone |
| `create/create --check` | every file is listed once, and each line names a file. Needs no database |
| `create/create --hash` | the hash of `order` and the files it names. `first-account.sql` is not in it: only a new Brain runs it, so a change of it needs no step |
| `create/create --oldest-api` | the oldest step whose API still works with the database that these files make |
| `create/upgrades/new-step "<what>" [function …]` | writes the next step |

What the API may call is made from the word *API* in the page of each folder, and compared with [`shared/contracts/database`](../../../shared/contracts/database/README.md).
