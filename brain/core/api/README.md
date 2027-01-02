# api

The program around the database. It lets people, **Agents** and **Packages** in, and does the work that waits.

- **Concern:** everything between the database and whoever asks it.
- **Without it:** the database holds everything and decides who may see it. But it does not know who is at the door, it speaks no HTTP, and it does nothing by itself.
- **With the others:** it asks [core/sql](../sql/README.md) for all that is kept and allowed, and the [Broker](../../../broker/README.md) for what is outside. People and programs come to it through [edge](../../edge/README.md);
  agents and the [installer](../../installer/README.md) ask by the same addresses as anybody. What was promised to each stands in the [contracts](../../shared/contracts/README.md).
- **Tried alone:** each folder by itself, without a database; its page says what stands in for the others, and what is not tried there. All of it together starts with `shared/deploy/run/start api`, from the folder `brain`, with the
  settings of [deploy](../../shared/deploy/README.md).

Each folder and each file has one concern, and each rule stands once: [how it is written](../../README.md#how-it-is-written).

## Anna writes a note, and an Automation answers

```
1  Anna presses «save»           is it Anna? The login in the browser says so                signin, server
2  the note is written           in Anna's name. The database decides whether Anna may       request, nodes
3  Boris has this note open      and sees the new text at once                               changes
4  an Automation begins          «a new note in Deals: ask Boris to read it»                 runs, language
5  it does its Steps             one after another, by the same road as Anna in 2            steps
6  a letter goes to Boris        the Broker sends it, for only the Broker has the key        connections
```

An **Agent** comes in by another door, `mcp`, and from there on it goes like Anna. Whoever was shown a **Site** comes by the door `guests`, and is given only what that **Site** says.

## The folders

From the ground up: each leans only on those before it, and `shared/checks` holds this.

- [request](request/README.md): **what every request carries**: who acts, how long it may take, and what is said when it is a no.
- [keys](keys/README.md): **what we give out and know again**: logins, codes, the keys of programs.
- [language](language/README.md): **in which a Package says what shall happen**.
- [changes](changes/README.md): **what is new**, and waiting for it.
- [nodes](nodes/README.md): **reading and writing Nodes**.
- [signin](signin/README.md): **who came**, and the programs that act for a person.
- [connections](connections/README.md): **a person's other services**, by the **Broker**.
- [guests](guests/README.md): **what somebody sees of a Site that was shared with them**.
- [erase](erase/README.md): **a person goes**, with all that is theirs.
- [steps](steps/README.md): **doing one Step**, for a **Tool** and an **Automation** alike.
- [tools](tools/README.md): **what can be done with what is open**.
- [mcp](mcp/README.md): **the door for Agents**.
- [runs](runs/README.md): **what is done without a person**.
- [server](server/README.md): **the process**, and the one list of addresses.

[requirements.txt](requirements.txt): **what has to be installed** for it, and for the tests of the contracts and the installer.

## How a no reads

A word for programs, a sentence for a person, and what helps to go on: `{"reason": "changed", "error": "Somebody changed it meanwhile. Read it again.", "rev": 4}`.

| Status | When |
|---|---|
| 400, 413, 422 | what was asked is wrong: its form, its length, or a text in it that could never work |
| 401 | sign in |
| 403 | one sees it, and may not do this |
| 404, 405 | not there, or not to be seen: these two are never told apart; the address is there, but not by this method |
| 409 | it cannot be as things stand now: somebody changed it, or it does not fit |
| 410 | it was there, and is no longer kept |
| 429 | a limit is reached |
| 500 | a fault of ours. The answer says no more; the log does |
| 503 | not now: ask again |

## What always holds

- The API says honestly who asks, and never decides itself who may see or change what. It comes to the database as the user with the fewest rights.
- What it remembers between two requests is a copy of what it can read again. So any number of these processes run side by side.
- Whoever changes a **Node** says which version they read, so nobody writes over what they have not seen.
