# deploy

How a **Brain** comes to run, on one machine or in a cluster, and how it goes back when something went wrong.

- **Concern:** how a **Brain** comes to run.
- **Without it:** there would be code and no **Brain**, and whoever puts one up would find the order of the steps by trying.
- **With the others:** it starts the API, lays [core/sql/create](../../core/sql/create/README.md) into the database and puts [edge](../../edge/README.md) before it. No other part asks it: people do.
- **Tried alone:** never on a **Brain** in use. The command of one machine is tried without Docker, the chart without a cluster, the image on an empty database, and a copy
  of that one is brought back; the pages of the folders say how. `run/verify` is tried against the examples of the contract [database](../contracts/database/README.md).

## Dana puts up a Brain

One image does everything. On one machine a single command, `compose/brain install dana@example.com`, goes this way from start to end; in a cluster each line is a job or a pod of its own.

```
1  the keys are made, on the spot             nobody sees them, and nothing is sent anywhere            run/new-keys
2  an empty PostgreSQL becomes a Brain        it waits for the one address that Dana named              run/start database
3  the API answers                            with its Worker                                           run/start api
4  Dana signs in                              from now on somebody keeps the Brain
5  the first Packages go in                   what people see. Without any the Brain stands empty       run/first-packages
6  is all well?                               asked every half hour in a cluster, by `status` on one    run/verify
```

## A new version, and back

The new image takes the database forward by the steps it lacks, while the old API goes on. If a step fails, it is taken back whole, and the old API goes on. If the new version is no good, Dana starts the image
before it, on the same database: `./brain back`, or `helm rollback`. Nothing that people wrote in between is lost.

Only when the data itself is no good does the copy come in, and then all that was written after it is lost: [The way back](#the-way-back).

## The folders and files

- [compose/](compose/README.md): **one machine**, by one command. Read this or the next.
- [helm/charts/brain/](helm/charts/brain/README.md): **a cluster**.
- [run/](run/README.md): **what the image can do**: made, started, filled, looked at, brought back. Read `start` with care.
- [images/](images/README.md): **what the image is made of**.
- [proofs/](proofs/README.md): **does an install work**.

## What always holds

- A command never prints a key, and never takes one as an argument, where others on the machine could read it.
- A database never goes back to an earlier form. It says itself which API still works with it.
- The API never holds the owner's way to the database, nor the private half of the machine's key.
- Until the first **Keeper** signed in, no **Package** goes in: else nobody would answer for it.

## Who runs a Brain sees to this

- **The database is PostgreSQL 17**, and nobody but the API, the jobs and the pooler connects to it. A person or a tool that holds a transaction open there holds up the news of every change for everybody.
- **What was answered is on disk.** `run/start` sets `synchronous_commit = on` for this database, whatever the server says. Nobody turns it off.
- **The server knows how large its disk is.** It is started with `-c brain.disk=10Gi`, out of the same value that makes its volume; `/` where the image of the Brain stands on that same disk, as with compose. Of a managed
  server whoever owns the database says it: `ALTER DATABASE … SET brain.disk = '100Gi'`. Below 15 % free `run/verify` says so and the **Keepers** of the Brain read it. When the disk is full nothing new is taken, and when
  the server finds no room for the next piece of its own log it stops, and nobody reads either until there is room.
- **Its memory is larger than what is read often.** A page that comes from a disk under load takes a quarter of a second. How much was found in memory PostgreSQL says itself: `SELECT round(100.0 * blks_hit / nullif(blks_hit + blks_read, 0), 1) FROM pg_stat_database WHERE datname = current_database()`. Under 99, give the server more.
- **A copy every day**: `pg_dump -Fc` of this one database. The two Secrets are not in it: keep them apart from it, and not only in the cluster. Try a copy with `run/restore` before you need one.

### Back to a moment

A copy holds what was there when it was made. To come back to a moment between two, the PostgreSQL server must keep every change: `wal_level = replica`, `archive_mode = on`, an `archive_command` that lays each finished
piece somewhere else than on this server, `archive_timeout = 60` so that no more than a minute can be lost, and a `pg_basebackup` every day. A managed server does this under the name "point-in-time recovery": see that it is on.

Then: a new server from the last base copy before the moment, `recovery_target_time` set to it and `recovery_target_action = promote`; `run/verify --of-a-copy` against it; then `BRAIN_DSN` is pointed there. We have no script for it, because it belongs to whoever runs the server.

## The way back

**Before each new version**, a copy: `pg_dump -Fc`. Keep with it which image ran, and have the keys it was made with.

**What went wrong decides:**

| What | One machine | A cluster |
|---|---|---|
| a step of the database failed | nothing to do: the step was taken back, and the old API goes on. `./brain back`, so that `.env` names it again | nothing to do: the old API goes on, and `helm rollback` puts the release right |
| the new API is no good, the data is | `./brain back` | `helm rollback` |
| the older API says that the database wants a newer one | the copy, below | the copy, below |
| the data itself is no good | the copy, below | the copy, below |

**The copy.** What was written after it is lost, and the **Automations** in it do again what they have done since: letters go out twice. So look first what has gone out, and end those **Automations** at once.

Whoever was erased after the copy was made comes back with it. If they had asked before it, the erase runs again by itself. If not, it must be asked again: the database of before says who, by the **Fact** `erase.done`.

1. Try it: `BRAIN_IMAGE=<the image that ran> run/restore <copy>`.
2. Stop the API: `docker compose stop api edge`; in a cluster, `kubectl scale deploy/<name>-api --replicas=0`.
3. Put the copy beside the database of now, and change their names. Nothing is deleted, so there must be room for the same again. On one machine, in the folder `compose`:

   ```bash
   docker compose exec -T postgres createdb -U postgres back
   docker compose exec -T postgres pg_restore -U postgres -d back --exit-on-error < brain.copy
   docker compose exec -T postgres psql -U postgres -c 'ALTER DATABASE brain RENAME TO brain_of_before' -c 'ALTER DATABASE back RENAME TO brain'
   ```

   In a cluster the same three, as the user in `owner.dsn`. On a new server the four users of the database are missing: first make a Brain in a database aside, by `run/start database`.
4. Start the image that ran, or a later one, the usual way: `./brain install` from the clone of that release, or `helm upgrade` with its values. `run/start database` gives the database back to `core_owner`, lets the users in and
   says again how long each may work.
5. With a **Broker**, the **Packages** next and the **Broker** last, with a list made anew from what an install of exactly those **Packages** sends (from `broker/`: `python -m vexa_broker.connections.from_packages`, which needs what the **Broker** needs, so its image has it too): with an old list it calls nothing of what they ask for.

**`brain_of_before` stays** until whoever runs the Brain has looked at what was written after the copy, and says that it may go; at the latest a month later, for it still holds what people have erased meanwhile. It is taken away
by hand, never by a program.

**The keys are those the Brain was made with.** `run/new-keys` refuses a database that holds a Brain, and `./brain install` a machine that has one: new keys open nothing of what the old ones closed. If the old ones are
lost, make new ones while the database is still empty and put the copy in afterwards: everybody signs in again.

## Changing a key

| Key | How |
|---|---|
| `encrypting.key` | put the present one into a Secret of its own as `encrypting.key` and name it in `secrets.before`; put a new one in its place. What the old one closed still opens. When the longest login is over, take the old one away |
| `signing.key`, with `signing.pub` | a new pair. Every program and every job signs in again |
| `machine.key`, with `machine.pub` | a new pair. Keys made on the machine before stop at once, the **Broker**'s and that of an agent beside the **Brain** too: make them new ones |
| the password of `core_app` or `core_reader` | change it in the line of the Secret, and run `start database`: it gives the user the password that stands there |

## Doors

This is for whoever starts the image or writes what starts it.

**In the image**

| Command | Takes | Gives | Refuses |
|---|---|---|---|
| `run/start` | the settings below | first `database`, then `api`: for one machine | as the two below |
| `run/start database` | `MIGRATE_DSN` | the database is made by `core/sql/create/create`, or taken through its next steps, one copy at a time. Which form it has, `core_form()` says. When a step makes older images useless, it says so before it takes it. In a cluster this is a job of its own, so the API never holds the owner's way to the database | exit 1: the database is newer than the image; it is of another form, or somebody else's; its files differ at the same step; a step failed, and is rolled back whole; it is empty and `FIRST_KEEPER_EMAIL` is not given |
| `run/start api` | `BRAIN_DSN` | the API runs: `main()` of [core/api/server](../../core/api/server/README.md). `MIGRATE_DSN` and the machine's private key are taken out of the environment first | exit 1: a setting is missing or has its old name; `oldest_api` of `core_form()` is newer than this image |
| `run/first-packages [--seen <number>] [--decide <what>]… <folder>…` | folders of Packages, in order; a later version of them too. None is a good answer: the Brain stands empty | after the first **Keeper** signed in: all put in together for everybody, in that person's name, by a key of the machine good for one day, once that person says yes on the page it names. It waits up to five minutes for the API. It takes `BRAIN_API`, `BRAIN_DSN`, `BRAIN_MACHINE_KEY` and `FIRST_KEEPER_EMAIL` | exit 1: nobody has signed in yet as `FIRST_KEEPER_EMAIL`, so nobody keeps the Brain, and nothing is put in; or, in the installer's words, when one is refused or something would be lost: then none is in |
| `run/verify [--of-a-copy]` | `VERIFY_DSN`, the user `core_reader`, and `BRAIN_API` | the report of [core/sql/health](../../core/sql/health/README.md), part by part, each with its own limit of time; whether the database runs with an API of this image: at a later step it may, after a way back, and that is said and is no fault; what `/readyz` says. A part that somebody's lock or the time kept back is asked for once more, then it says so. Whoever is not reached is asked again for half a minute. In a cluster `verify.seconds` ends it, 1500 | exit 1, with its name: a number that must be nought and is not, or was not looked at whole; a part that could not be read; the API is not ready. With `--of-a-copy` a **Worker** that is off is said as a thing to do, and is no fault |

**On the machine**

| Command | Takes | Gives | Refuses |
|---|---|---|---|
| `run/new-keys [--into <folder>]` | on stdin, how the owner reaches the database | the two Secrets below, on stdout and meant for a pipe; with `--into`, a folder for each, which only you can read | exit 1 when stdout is a screen. It never replaces a key: `kubectl create` refuses a Secret that is there, and `--into` a file that is; and it refuses a database that holds a Brain, if it can reach it |
| `run/restore <copy>` | a file of `pg_dump -Fc`; `BRAIN_IMAGE`, the image to try it with; `RESTORE_SECONDS`, how long it may take, 7200 | the copy is put up in a new, empty PostgreSQL 17, in containers called `brain-trial-restore-<mark>` and something behind it; `run/verify` is run on it, and `command check` of core/api/server | exit 1 when it does not come up or a count is wrong. It never touches the database in use, and has no network, so no **Automation** in the copy reaches anybody |
| `compose/brain install <email>` | the address of the first Keeper | a Brain on one machine | exit 1, with what is missing |
| `compose/brain` `token <file>`, `packages`, `signin-link`, `back`, `status`, `stop`, `uninstall` | | as `compose/brain help` says. `token` puts the key into the file and shows it nowhere. `uninstall` keeps the data unless it is told otherwise in so many words | |

**Settings of the image.** The compose file, the chart and this page name the same ones; a check compares them with what the code reads. A start with an old name is refused, and the message says the new one.
One that is empty counts as not given.

| Setting | What it is |
|---|---|
| `BRAIN_LISTEN_ON` | the address the API listens on. It has no usual value: `0.0.0.0` in a container that others reach, `127.0.0.1` where they do not |
| `BRAIN_DSN` | how the API reaches the database, as the user with the fewest rights |
| `MIGRATE_DSN` | how `run/start` makes it. The API does not get this one |
| `VERIFY_DSN` | how `run/verify` reads it. The API does not get this one either |
| `BRAIN_LISTEN_DSN` | how the API reaches the database past a pooler, for the few connections that must stay its own. Only where `BRAIN_DSN` names a pooler |
| `CORE_APP_CONNECTIONS` | how many connections the API may have in all its copies together. For `run/start database` |
| `BRAIN_API` | where the API answers, inside the network. For `run/verify` and `run/first-packages` |
| `FIRST_KEEPER_EMAIL` | whoever proves this address first keeps the Brain. Needed once, by `run/start database`. A service of `BRAIN_SIGNIN` proves it, or a link made on the machine: a new Brain needs one of the two |
| `BRAIN_ENCRYPTING_KEY`, `BRAIN_ENCRYPTING_KEY_BEFORE` | files: the key logins and codes are closed with, and the one before it, which only opens |
| `BRAIN_SIGNING_KEY` | a file: the API's own signing key, for programs, jobs and the installer |
| `BRAIN_MACHINE_PUBKEY` | a file: the public half of the machine's key. The API can check a key made on the machine and cannot make one |
| `BRAIN_MACHINE_KEY` | a file: its private half. Only for `command key` of core/api/server; never given to the API |
| `BRAIN_SIGNIN` | a folder: for each service one signs in by, `<id>.json` as [signin](../../core/api/signin/README.md) describes it, and its secret beside it in `<id>.secret`. Without it people come in by a link |
| `BRAIN_MADE_UP_PEOPLE` | `yes` on the server of a trial alone: made-up people, with addresses of `.test`, come in by a link beside a service ([signin](../../core/api/signin/README.md)). Never for customers |
| `PANEL_ORIGIN` | the main address, https |
| `CONFIRM_ORIGIN` | the address of the confirm page, https, a host of its own. Without it there is none |
| `BRAIN_PAGES_HOST` | the host above the pages of people, of another site than the main one. Without it no page has an address of its own |
| `BRAIN_PERSON_KEYS` | a folder: `<id of the Account>.pub`, the public key of a person who signs what they do. Without it nobody does |
| `BRAIN_IDS_FROM` | only for a Brain that was moved here by core/move: the id that the ids of its **Accounts** followed from. So whoever signs in finds the **Account** they had. A new Brain has none |
| `BRAIN_BROKER`, `BRAIN_BROKER_HUMAN_KEY_FILE` | the address of the **Broker**, and the one of its keys that the API speaks with. Both or none |
| `BRAIN_BUILD` | which build this is; `/v1/health` gives it |
| `BRAIN_POOL_MAX` | the most connections of one copy to the database |
| `BRAIN_POOL_FOR_COUNTS` | how many of 100 of them large counts may have at one time, those along a ladder. Usual is 25, and one at the least |

**Settings of one machine.** `compose/brain` keeps them in `.env` for the compose file, and the image knows none of them. A person says `BRAIN_HOST`, `BRAIN_HTTPS_PORT`, `BRAIN_HTTP_PORT`, `BRAIN_BIND`, `BRAIN_PROXY`, `BRAIN_PROJECT`, `BRAIN_PULL`,
told in [compose](compose/README.md). It works out `BRAIN_KEEPER_EMAIL`, `BRAIN_ORIGIN`, `BRAIN_UID`, `BRAIN_GID`, `BRAIN_IMAGE`,
and `BRAIN_IMAGE_BEFORE` and `EDGE_IMAGE_BEFORE`, the images of the install before this one, for `./brain back`.

**Which images.** The release writes them: `compose/images.env`, and `image` and `edge.image` for a cluster. Until a release has done so there are none, and an install stops and says it.

**The first line of the ledger.** It is empty until the first real Brain of this form. That release writes the answer of `core/sql/create/create --hash` there, before its image is built: from then on
every change of `core/sql` is a step ([upgrades](../../core/sql/create/upgrades/README.md), «The first line»).

**The two Secrets of `run/new-keys`:**

| Secret | Holds | Who reads it |
|---|---|---|
| `brain` | `app.dsn`, `verify.dsn`, `encrypting.key`, `signing.key`, `signing.pub`, `machine.pub` | the API; `run/verify` its own line; the **Broker** `signing.pub` alone |
| `brain-admin` | `owner.dsn`, `machine.key` | the job that makes the database, the one that puts in **Packages**, and `command` on the machine. Never the API |

`encrypting.key` is 32 bytes in url-safe base64; the others are Ed25519 in PEM. `app.dsn` and `verify.dsn` are the owner's line with another user and a password of their own.

**Ports of the API:** 8080 main, 8081 pages and published sites, 8082 confirm. `edge` hands on to these, and nobody else outside reaches them. The pooler of the database is an optional part of the chart, off by default.
