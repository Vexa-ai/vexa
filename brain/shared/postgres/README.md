# postgres

How the **Brain** speaks to its database: over `libpq`, the library of PostgreSQL itself, which stands wherever `psql` does. No package of Python is needed for it, and `libpq` is under the PostgreSQL licence.

- **Concern:** the road to the database: a question goes out, its answer comes back.
- **Without it:** somebody else's library would be needed between us and every row that people wrote.
- **With the others:** it asks `libpq` alone, and knows nothing of the **Brain**. The API, the programs of [deploy](../deploy/README.md), [stand](../stand/README.md) and [load](../load/README.md) ask it.
- **Tried alone:** only with a PostgreSQL: [tests/driver.py](tests/driver.py) asks a real and empty one that [stand](../stand/README.md) makes, with the first folder of `core/sql` in it. Nothing stands in for the server.

## Anna's note is read

```
1  the API borrows a connection            its own pool, core/api/request
2  BEGIN, and who asks is said             transaction()
3  SELECT … WHERE id = %s   (Anna's note)  the text of the question goes by itself, and the value beside it
4  a row comes back                        an id is a text, a time a datetime, the body a dict
5  COMMIT, or ROLLBACK if anything failed  transaction()
```

A value never becomes a part of the question, so nothing a person wrote is ever read as a command.

## The files

- [connection.py](connection.py): **a connection, a question and its answer**, and what is raised when there is none. The only file that knows how `libpq` is called.
- [room.py](room.py): **how much of its disk is free**, when its server was told how large that is.
- [values.py](values.py): **how a value goes and how it comes back**: the table stands at its top.

## What always holds

- A text with a zero in it, or with half a sign, is refused with 22021 before it is sent: `libpq` would read it up to the zero, and the rest would be lost.
- A transaction does not open inside another. What is to be tried within one is written `SAVEPOINT`.
- A waiting question holds up no other thread.
- A connection made with `keeps` has each question planned once, 100 at the most. When what it reads was changed, the plan is refused once and goes.
- What the server only remarks upon is written nowhere: it may hold what people wrote.
- `libpq` 17 or later: the older ones cannot let a plan go through a pooler, nor cut off a question over TLS.

## Doors

This is for whoever writes code that asks the database. A question has `%s` for each value, or `%(name)s` when they come as a dict, and `%%` for a % where values are given.

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `connect` | `address = ""`: words, a `postgresql://` address, or nothing and the `PG…` of the environment. `keeps = False`. `**more`: words of `libpq`, before those of the address | a connection, for a `with` too | `NoConnection` |
| `.execute` | `sql: str, given = None` | the answer: `fetchall()`, `fetchone()`, `rowcount`, `description`: the names of the columns or None. A row is read by place or by name | `Error` |
| `.transaction` | | for a `with`: all of it is kept, or nothing | `Error`: it is open already |
| `.cancel` | said by another thread | nothing. What runs on it ends with 57014 | |
| `.idle`, `.closed`, `.close` | | whether it can be lent to the next; whether it was closed; nothing | |
| `.database`, `.hashed` | `hashed`: `user: str, password: str` | the name of the database; what the server keeps instead of the password | |
| `Error` | | `sqlstate`, `says`, `detail`, `constraint`, `function`, each as the server names it or None | |
| `NoConnection` | | an `Error` with 08006: not reached, or it broke. What was being written may be in or not | |
| `parts_of`, `address_of` | an address; `{word: text}` | the one as the other | `Error`: it is no address |
| `name`, `literal` | a text | the same as a name or as a value in a question, for what takes no `%s`, such as `CREATE DATABASE` | |
| `room.percent_free`, `room.ASKED`, `room.FEWEST` | the two values that the question `ASKED` gives | how many percent of the disk are free, None when nobody told the server of its disk; the question; 15, below which one is told | |
