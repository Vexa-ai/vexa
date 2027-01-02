# core/sql

The database of the **Brain**, and the one place that decides who may see and change what.

- **Concern:** to keep what was written so that nobody gets what they may not see.
- **Without it:** nothing would be remembered, and each program would decide by itself who may see it.
- **With the others:** it asks nobody. The [API](../api/README.md) asks it, by what stands in one [contract](../../shared/contracts/database/README.md). The people who run the **Brain** ask it for the report of [health](health/README.md), and make it with [create](create/README.md).
- **Tried alone:** on a PostgreSQL of the major version production runs, with nothing of the API: [how it is tried](#how-it-is-tried). There is no stand-in for PostgreSQL, since its rules are what is being tried. The folders below are not
  tried without each other: each has all those loaded before it as they are.

Each folder and each file has one concern, and each rule stands once: [how it is written](../../README.md#how-it-is-written).

## Anna opens the notes

```
Anna's page  ──  «the notes, please»  ──>  the API  ──  «Anna asks»  ──>  the database  ──>  the notes Anna may see
```

Nobody on the way asked whether Anna may see them. The page did not, and the API did not: it only proved that it is Anna. So a page that somebody writes badly, or a mistake in the API, shows Anna nothing
that is not for Anna. The database decides, and every rule stands in it once.

## The folders

Each is one topic. They stand in the order in which they are read. `nodes` and `access` lean on each other; else each leans only on those above it. The order in which the files go in, [create/order](create/order) says.

- [tables/](tables/README.md): **what the Brain keeps**: twelve tables, with pictures.
- [nodes/](nodes/README.md): **how a Node is made and named**, and how each change of it leaves a **Fact**.
- [access/](access/README.md): **who sees, who changes**, and who may give that to others.
- [life/](life/README.md): **how a Node ends**, and how it comes back.
- [reading/](reading/README.md): **every way to read**: find, open, count, follow the changes.
- [packages/](packages/README.md): **what a Package adds**, for whom it holds, and how its next version comes in.
- [work/](work/README.md): **what happens without a person**: runs, the **Worker**, **Agents**, limits.
- [erase/](erase/README.md): **how a person erases themselves** for good.
- [health/](health/README.md): **what keeps this Brain well**, and is it so.
- [create/](create/README.md): **how a database comes to be**: made new, or brought to a newer version.

## What always holds

- Nothing is open to the API but the tables and functions that one list names, [create/api-may-call.sql](create/api-may-call.sql).
- The database calls nobody: no network, no file, no timer. The **Worker** asks it what is due.
- It checks no signature and holds no password. The API proves who is calling.
- It knows no **Package** by name.
- A changed file needs a step, so that a **Brain** in use gets the change too: [create/upgrades/](create/upgrades/README.md).

## How it is tried

```
core/sql/create/create --check          every file is listed once; no database needed
shared/checks/places                    each folder leans only on those above it; no database needed
core/tests/run --only core/sql/access   the tests of one folder, on a Linux machine: a PostgreSQL is made in Docker for them
```

## Doors

This is for whoever writes code that calls these functions. It holds for every folder of `core/sql`, so that no page says it again. Each folder names its own doors in its page, under this heading.

| | |
|---|---|
| Names | Every function is called `core_…` and stands in the schema `public`. The users of the database are called so too: `core_owner`, `core_app` (the API), `core_facts`, `core_reader` |
| Who may call a door | *API*: the API, and any function of the database. *inside*: functions of the database alone; the API has no right to it |
| Where a right to call is given | in [`create/api-may-call.sql`](create/README.md) and nowhere else. No other file grants anything to `core_app`. A README that says *API* is what that list is made from |
| How a function is written | `SET search_path = pg_catalog, pg_temp`, and `public.` before every name. `SECURITY DEFINER` where it must see more than the caller. What is asked at every question is `plpgsql`: it keeps its plan, while PostgreSQL plans a function in `sql` anew at each call |
| Doors with many arguments | called by the names of the arguments: `core_act_as(account => …, through => …)` |
| A door that takes out old rows | `core_end_…(most int) returns int`: at most so many, and how many went. *inside*: [`health/upkeep.sql`](health/README.md) alone calls them, and asks there who is calling |

A door refuses with one of these codes and no other. The same list is in `codes` of [`api_may.json`](../../shared/contracts/database/api_may.json). A new one is written here first.

| Code | What it means |
|---|---|
| `42501` | Not allowed, or not there for this caller: both in the same words. The rules of [access](access/README.md) say it, and nobody else. DETAIL `{"right_ended": time}`: the caller had a Right to it, and it ended then |
| `VX004` | The caller sees it, but may not do this. DETAIL is one word where it helps to go on. `sign_in_again`: they may, once they signed in again. `{"right_ended": time}`: as above |
| `VX006` | It could be for several **Groups**, or a name leads to another **Node** in each. DETAIL `{"groups": [id]}`: say which |
| `VX007` | Nobody acts, or whoever acts can act no more: ended, erased, or their login, key or job is over |
| `25001` | A link is written at read committed only. A fault of whoever wrote the call, never of the caller |
| `25006` | A write by somebody who only looks, or the end of one that only tries. PostgreSQL's own |
| `22023` | A wrong argument |
| `23505` | Taken already |
| `23514` | It does not fit as things stand. CONSTRAINT or DETAIL is one word for the case, where the door names one. `node_rev`: the version named is not the newest; DETAIL `{"rev": n}` says which one is |
| `VX001` | Past a limit. DETAIL `{"what", "until"}` |
| `54000` | More than one answer may hold, or than a **Setting** lets be sorted or counted |
| `40001` | Another write came between: start again |
| `40P01` | Two writes waited for each other, and this one was ended: start again. PostgreSQL's own |
| `55P03` | Another write holds what this one needs: ask again |
| `55006` | Somebody else is connected. Only on the machine |

A code that is not here is a fault, never a refusal. So are the codes of PostgreSQL for a time that is over or a connection that is lost.

### In which order the triggers of a table fire

PostgreSQL fires the triggers of one table by name. A trigger on `node`, `link` or `fact` begins with the letter of its place, so that the order is read and not guessed:

| | Before the row is written |
|---|---|
| `a_` | takes the lock on the **Groups**; puts it somewhere else: into the **Group**'s own **Collection** |
| `b_` | takes the other locks |
| `c_` | may this caller do it |
| `d_` | does it fit its **Kind** |
| `e_` | the last word on the row: by whose hand it came and what caused it, `told`, `quiet` |

| | After it is written |
|---|---|
| `b_` | the table `inside` |
| `c_` | the **Fact**, and the news of it |
| `d_` | everything else: the **Keeper** of a new **Group**, does the **Node** fit its **Kind**, who may find it |
| `f_` | a yes that was given is carried out |

What a write noted for itself (the table `mark`) is worked off when it closes: first `a_`, which lets nothing of a try be kept, then `d_`, who may find what, and with `zz_` the notes go.

One goes before them all: when a **Node** is taken away, its links go first (`"A_links_go"`), before the foreign keys of PostgreSQL.
