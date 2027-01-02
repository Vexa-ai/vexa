# server

The process itself: it starts, listens, finds out who is asking, and hands each request to the one function that answers it.

- **Concern:** to be the running process through which a request reaches the function that answers it.
- **Without it:** all the other folders would be there, and nobody could ask them anything: no port is open, no address is known, nothing is started.
- **With the others:** it stands above all other folders of `core/api` and asks them for what an address promises; none of them calls it. It hands them the real database, internet and clock, and starts the **Worker** of
  [runs](../runs/README.md). People, programs, agents and the [Broker](../../../../broker/README.md) ask it by its [addresses](#doors) alone.
- **Tried alone:** without a database and a network. [stand_in.py](tests/stand_in.py) says who asks and when, and the database is the stand-in of [stand](../../../shared/stand/README.md), made from its contract. For the folders
  behind the addresses each test puts in answers of its own; for the contract `api` these are its examples. The code of those folders must lie beside it, for it names their doors.

## Anna opens a note

Anna's browser asks for `GET /v1/node/<the note>`. This is what happens, and which file does it:

```
1  the request is read       from the connection, and no more of it than this address takes       connection
2  is there such an address? yes. What is not in the list is not there                           addresses
3  who is it, may they come? Anna, by the login in the cookie; to this address a person may      caller
4  what is asked?            the note with this id                                               at_v1
5  the note                  given by the folder nodes, which asks the database as Anna          at_v1
6  the answer goes out       as JSON, and one line goes into the log                             answer, connection
```

Whether Anna may see this note is not asked here. That the database says. Here it is only told, honestly, who is asking.

## The files

Read these two with care:

- [addresses.py](addresses.py): **every address there is, and who may come to it**, a line each. What has no line is refused, and a line that does not say who may come stops the start.
- [caller.py](caller.py): **who is asking**, in which **Group** and **Session**. Whoever shows a key is judged by the key alone, never by a cookie beside it. For every key let through it is asked whether its person is still let in.

How a request goes:

- [connection.py](connection.py): **a connection**: a request is read from it, and what came out is sent. Who only waits or listens keeps the socket, and gives the thread back.
- [places.py](places.py): **who is worked at now, and whose turn is next**. One **Account** has a quarter of the places at the most, and waits two seconds for its turn before it hears no. What is large waits too, until there is room in memory for it ([room.py](../request/room.py)): a small thing is never held up by it.
- [request.py](request.py): **one request**, from its address to its answer. It knows no connection, so a test gives it a request.
- [arguments.py](arguments.py): **what was said** in an address or a body, by its names. A name nobody knows is refused, for a misspelt one would else be passed over in silence.
- [answer.py](answer.py): **how an answer goes out**. To a person in a browser a no is a page with a link that leads on, to a program JSON.

What answers. These only read what was asked and hand it to the folder that does it:

- [at_v1.py](at_v1.py): **what stands under `/v1` and `/mcp`**, for pages and programs; but not a **Site**, a yes and the health, which the files below answer.
- [at_api.py](at_api.py): **what stands under `/api`, `/connect` and `/approve`**: signing in, the end of an **Account**, programs, other services.
- [at_guests.py](at_guests.py): **what stands under `/shared`**, for whoever was shown a **Site**, and what its maker asks about it.
- [to_sign_in.py](to_sign_in.py): **where somebody goes who has to sign in first**, and how they come back to the same page.
- [pages.py](pages.py): **the pages that Packages bring**: which file an address of the main host leads to, under which rules for the browser, and how long it is kept.
- [room.py](room.py): **the room a page of a person is shown in**, at an address of its own, from which it can tell nobody anything.
- [published.py](published.py): **the sites that a Keeper of the Brain published**.
- [confirm.py](confirm.py): **the page where a person says yes** to what a program asked for. Of an install it shows where it sends something, what it tells agents and who sees what; of a **Setting** the old value and the new one, for whom it counts, and in one line what the change risks.
- [broker_today.py](broker_today.py): **how the Broker of today asks**, at five addresses and by the names of before. It goes when the **Broker** changes.

The process:

- [start.py](start.py): **every setting there is**, what is started, and how it stops.
- [command.py](command.py): **what one can do on the machine**: make a key or take it back, make a link to sign in, look whether what is made from the truth still agrees with it, make it anew.
- [ready.py](ready.py): **may requests come here now?** The machine asks it every few seconds. Anybody may ask whether it works, and which build it is.
- [wire.py](wire.py): **the real database, internet, clock and chance**. Everywhere else they are only named, so a test can put in others.

## What always holds

- Nothing is answered before it is known who asks. A key that opens nothing is a no, and never a login instead.
- What could not be read is «not now», and never «nobody» or «not there».
- A page whose script acts with the login of whoever looks is served only when a **Keeper** of «all», or an install there, wrote its text last. A page that a person wrote is shown on an address of its own, where there is no login.
- A yes on the confirm page does exactly what was on the page, once: its text is compared again when it is pressed, and the yes stands in the same write as what it allows.
- When the process is told to stop, `/readyz` says so at once, and what is at work is finished, for 30 seconds at the most. A browser that listens opens its stream anew and goes on after the last line it had.
- The log has no address, for an address has ids in it, and no name of a person.
- With `MIGRATE_DSN` or `BRAIN_MACHINE_KEY` among its settings the process does not start: the one that answers people could then do all that the machine may.

## Doors

Its doors are the addresses, the start and the commands.

**The addresses** stand in the contract [api](../../../shared/contracts/api/README.md), each with who may come, what it takes and what it gives; `shared/checks/made` compares it with [addresses.py](addresses.py). There are three ports,
and `edge` hands on to them: 8080 the main host, 8081 pages and published sites, 8082 the confirm page.

**Who comes, and as what.** A request came from outside when it carries `CF-Connecting-IP`, which `edge` always writes. To whoever came so an address for the inside is 404.

| Who | How they are known | `through` |
|---|---|---|
| anyone | nobody looks | `nobody` |
| browser; browser by code | the login's cookie, and at a write this host's own Origin | `browser`; on the confirm page `confirm` |
| machine, program, job, installer | a key of this kind, after `Authorization: Bearer` | the same word |
| agent, broker | the same, and only from inside | `agent`, `connection` |
| a **Guest**, at the addresses under `/shared` | the cookie that the key of a link gave this browser for this **Site**, or else the login's cookie: [guests](../guests/README.md) | `site` |

`Brain-Group` is the header that says in which **Group** one works now. A program that sends none works in the **Group** its person chose for it, when they let it in or later at `POST /api/auth/programs`. The browser of a person gets a
cookie with the **Group** it named last, and the page where a program is let in begins with that one. `installer` and `broker` only look; an event of the **Broker** is written by the **Grant** it came for.

**A no before the function is called**

| Code | `reason` | When |
|---|---|---|
| 400 | `invalid` | it cannot be read |
| 401 | `sign_in` | nobody is signed in, or the key opens nothing. A person who opened a page is sent to sign in, and comes back |
| 403 | `not_here`, `begun_by_code`, `not_from_here` | signed in, but not one of those who may come; a write from another site |
| 404, 405 | `not_found`, `not_this_way` | no such address; not by this method |
| 413 | `too_big` | longer than the address takes: 1,000,000 bytes of JSON, 4,000,000 of an install, a file 8 MiB; than 8000 bytes from whoever showed neither login nor key |
| 429 | `limit` | one **Account**, or one place on the network, has a quarter of the requests at work and none came free in two seconds, or it has a twentieth of those that wait for something new |
| 503 | `busy` | too much at once, and no place came free in two seconds, or no room for something large in ten; or the queue for the database is longer than ten seconds. `Retry-After` says when to ask again, by the length of that queue, and the sentence says the same |
| 503 | `away`, `full` | the database is not there; its disk is full, and reading goes on |

A POST that made something is 201, one that waits for a person's yes 202. Each answer has the number of the request in `X-Request-Id`; the log has it too.

**The start and the commands**

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `start.main` | | nothing, when the process has stopped | the process ends with one line that names the setting, never its value |
| `wire.real` | the settings and the keys | an `Outside` with the real ones | |

`start.SETTINGS` is the one list of the settings, with form and usual value; what each is for says [deploy](../../../shared/deploy/README.md), and `shared/checks` compares the two.

`python -m core.api.server.command <command>`, for whoever has the machine. It ends with 0: done; 1: refused, with one line why; 2: called in a wrong way.

| Command | Takes | Gives | Refuses |
|---|---|---|---|
| `key` | `--for <address or id of an Account>`, `--what machine\|broker`, `--days <1 to 15>`, `--into <file>`; or `--for` with `--take-back <id>`. Of an agent beside the core `--what agent` stands in the place of `--for` | the key in that file, which only its owner can read; on the screen only its id. A **Fact** says it | the file is there; the **Worker** or the **Account** of a **Group**; a key `broker` for another than the **Broker**, or another key for it; no such **Account** |
| `link` | `<address>`, `--confirm` | a link to sign in, once; with `--confirm` one for the host of the confirm page | where there is a service to sign in with; `--confirm` where there is no such host |
| `check` | | what [sql/health](../../sql/health/README.md) found: a line each, and how many differ from what they are made from. 1 when one is not nought | no `MIGRATE_DSN` |
| `again` | | the same made anew: a line each, how many were changed | the API still runs |

## Its tests

Each by itself, from the folder `brain`: `python3 -m unittest core.api.server.tests.test_confirm`.

- [test_who_may_come.py](tests/test_who_may_come.py): nobody comes where they may not.
- [test_confirm.py](tests/test_confirm.py): a yes holds for what was seen, and once.
- [test_connecting.py](tests/test_connecting.py): nobody who connects a service, signs in or is refused ends on a page that leads nowhere.
- [test_pages.py](tests/test_pages.py): nothing is served that no **Package** named.
- [test_connection.py](tests/test_connection.py): everybody hears something when all places are taken, nobody has more than their share, and who came through edge is known.
- [test_start.py](tests/test_start.py), [test_ready.py](tests/test_ready.py), [test_command.py](tests/test_command.py): a wrong setting stops the start; when no requests come here; for whom a key is made.
- [test_contract_api.py](tests/test_contract_api.py), [test_contract_broker.py](tests/test_contract_broker.py): the examples of the contracts [api](../../../shared/contracts/api/README.md) and [broker](../../../shared/contracts/broker/README.md).

The whole process, and its threads under load, are tried in [whole](../../tests/whole) and [many-at-once](../../tests/many-at-once).
