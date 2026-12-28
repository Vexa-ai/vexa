# core/sql

The core's database, and the one place that decides who may see and change what. Each folder is one topic, each file one part of it.
Every rule is written once.

## How it works

```
the API ──> a function or a table open to it ──> access: may this caller? ──> records: three tables, and a line of history
```

The API states who is calling, then calls a function or reads a table. No other function and no other table is open to it.
For example, Anna's page asks for her notes and gets the notes Anna may see. The page did not ask whether she may.

## The tree

```
sql/
  README.md             this page
  records/              what a brain holds: three tables, and what is always true of them
  access/               who may see, and who may change
  reading/              every way to read: find, open, count, follow changes
  signin/               sign-in codes, codes used once, the end of a session
  erase/                erasing: a record, its heirs, a set; a person's own account
  packages/             what a package adds; release/ how its release is put in force
  work/                 what happens without a person: the queue, the worker, agents, limits
  operating/            what the people who run this brain set and look at
  steps/                how a brain that already runs gets here from an older version
  carry                 copies the records of an older brain into a new database made from these files, and checks every made table
  api_may.json          every function and table the API may use, with examples a test runs
  order                 the order the files are loaded in: a table comes before what looks at it
  logins.sql            the four database logins and what each may do; loaded first
  create-database.sh    makes the database of a new brain from these files; the only installer
  first-operator.sql    the first records of a new brain: the operator, and the record of limits; loaded last, once
```

Read `records`, then `access`: the other four stand on them. Each folder's page explains how it works.

A new file is added to `order`; without its line the install stops and names it. A changed file needs a step (`steps/`).
A brain made before the steps began again is carried, not stepped: `carry <older database> <new database>`, with psql alone.
After a carry by hand, on the new database as its owner: load `shared/deploy/sql/bookkeeping.sql`, then write its one row,
`INSERT INTO brain_deploy.schema_version (seq, sql_sha, build, compat_min) VALUES (1, '<create-database.sh --hash>', 'carried', 1)`; then migrate.
A new function for the API is granted at the end of its file.

## What it does not do

- It calls nobody: no network, no file, no timer. The worker asks it what is due.
- It checks no signature and holds no password. The API proves who is calling; a password is set by whoever runs the server.
- It knows no package by name.

## Run and check it alone

It needs a PostgreSQL of the major version production runs, and nothing else. There is no stand-in for it: its rules are what is
being checked.

```
core/sql/create-database.sh --check     # every file is listed once; no database needed
```
