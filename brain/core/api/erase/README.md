# erase

A person asks to be erased, and when the day has come, it is done.

- **Concern:** a person goes out of the **Brain**.
- **Without it:** nobody could take themselves and their texts out, and the key to their calendar would stay behind with nobody who knows of it.
- **With the others:** what goes and what stays is worked out in the database: [erase](../../sql/erase/README.md), and [life](../../sql/life/README.md) where only the **Account** ends. What is outside is closed by
  [connections](../connections/README.md), and whether a signature is theirs says [signin](../signin/README.md). The person asks it through [server](../server/README.md); the day that comes is seen to by
  [runs](../runs/README.md), which also tells the **Keepers**.
- **Tried alone:** `python3 -m unittest core/api/erase/tests/test_*.py`, from the folder `brain`, with no database: nobody is erased. Each test plays the database, and what is outside, itself.

## Anna wants to be gone

Texts are erased in a moment. But Anna has a calendar connected too, and its key lies at the [Broker](../../../../broker/README.md). If the texts went first, nobody would know any more that there is a key.
And if Anna pressed the button by mistake, or somebody else did at Anna's open computer, all would be lost. So it takes seven days, and has an order.

```
1  Anna signs in once more and asks             «waiting», and the day: in a week                         ask.py
2  Anna changes their mind within the week      as if it had not been asked                               ask.py
3  the day has come                             the Account is shut: from here on nothing new begins      erase.py
4  what is outside is closed                    the calendar's key goes. Nobody goes on before it has     erase.py, connections/disconnect.py
5  it begins                                    Anna's name goes. From here on there is no way back       core/sql/erase
6  the texts are erased, piece by piece         what is in a Group where others work stays                 core/sql/erase
```

If the **Broker** is down that day, Anna is not kept waiting for ever. For an hour and a half it is asked ten times. Then Anna is erased all the same, and the Brain goes on asking for the key alone. The **Keepers** hear each day
which one is still open, by the name of the service, until it is gone.

If something of ours is broken and it cannot even begin, Anna is not left shut out: after ten tries the **Account** is opened again, and the **Keepers** of the Brain hear of it. Anna can come in and take it back, or is erased a day
later at the soonest. Once it has begun, it is tried until it is done, and after a day the **Keepers** hear that it is not.

## The files

Read this one with care:

- [erase.py](erase.py): **the day has come**: in which order it is done, and what happens when it does not get to the end.

The others are short to understand:

- [ask.py](ask.py): **asking, looking how it stands, taking it back**.

## What always holds

- **Nobody asks for anybody else** to be erased. It is always about the caller, and no program, job or key of a machine can ask.
- **Just signed in, or signed.** Whoever holds a key of their own signs a text instead. One signature asks once.
- **No text goes before the key outside was asked for.** When nobody can confirm that a key is gone, it is erased all the same after two minutes, and the **Keepers** hear so. When nobody answers at all, after an hour and a half.
- **Nobody stays shut out because something is broken**, as long as nothing has gone.
- **Each part may be done twice.** Broken off anywhere, it goes on from there, also after a restart.
- **One that fails holds up nobody else.**

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

`caller` is `Caller` of [request](../request/README.md). The three of `ask` give `{"state", "due", "needs_keepers"}`: `none`, `waiting` or `under_way`; the time from which it is done; and the **Groups** that need another **Keeper** before.
Each may refuse 401 `sign_in`, and 503 `busy`: it is as it was, and never said to be «none» because it could not be read.

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `ask.ask` | `caller, signed=None, keepers=None`. `signed`: `{content, signer, signature}`; `keepers`: `{Group: who keeps it from now on}` | `waiting`. Asked again, it gives the first day and moves nothing | 400 `invalid`: a signed text of a wrong form; 403 `sign_in_again`, `begun_by_code`; 403 `not_signed`: not this person's key, not for an erase, or late; 409 `already_done`: this signature asked once; 409 `last_keeper`: a **Group** needs another **Keeper** first; 409 `under_way` |
| `ask.state` | `caller` | how it stands | |
| `ask.take_back` | `caller` | `none`, also when nothing was asked for | 409 `under_way`: too late |
| `erase.erase_when_due` | nothing. The **Worker** calls it once a minute | of how many the **Keepers** must hear: tried in vain to the last, not done a day after it began, or erased though nobody could say that a key is gone. `runs/upkeep.py` tells them | never |
| `erase.waiting_for_a_keeper` | nothing. The **Worker** asks it after each try | of how many the day has come, and a **Group** of theirs needs another **Keeper** first | never |

The **Nodes** of one person go 160 at a time, for half a minute of each minute. While such a piece is written, about a second, whoever puts something into a **Collection** waits for it. Joining a **Group** and installing a
**Package** wait for the last piece alone. Reading and writing texts go on. A hundred thousand **Nodes** take some half an hour.

How long it waits is the **Setting** `erase_after_days`.

## Its tests

- [test_ask.py](tests/test_ask.py): nobody is erased by somebody else's word, or by one signature twice.
- [test_erase.py](tests/test_erase.py): no text goes before what is outside has, one that fails holds up nobody else, and nobody stays shut out.
