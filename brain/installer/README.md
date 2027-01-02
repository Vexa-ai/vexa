# installer

Puts a **Package** into a **Brain**: reads its folder, makes **Nodes** of what is written there, and sends them.

- **Concern:** making the **Nodes** of a **Brain** out of the folder of a **Package**.
- **Without it:** no **Package** could come in, and the **Brain** would stand empty.
- **With the others:** it asks the **Brain** in the form of [package](../shared/contracts/package/README.md), and the core's own [language](../core/api/language/README.md) whether a text in it is right. A person types its command, or
  [deploy](../shared/deploy/README.md) does with the first **Packages**.
- **Tried alone:** its tests need no **Brain**, no database and no network. Where the **Brain** would answer, the one in memory of [stand](../shared/stand/README.md) says what the contract says. The language of the core is not played: it is there as it is.

Each folder and each file has one concern, and each rule stands once: [how it is written](../README.md#how-it-is-written).

## Anna installs Notes for Acme

Carl wrote the **Package** Notes: a folder with a few files that say there is such a thing as a Memo, how its page looks, and what can be done with it. Anna keeps the **Group** Acme and wants it there:

```
python3 -m installer.pkg install notes --brain https://brain.example --at <the id of Acme>
```

```
1  who asks?              Anna says yes in the browser, once with the word `sign_in`. That key only looks   send/sign_in.py
2  what is in the folder? its files are read as text. Nothing in them is run                                read/
3  what do they bring?    a Memo, its page, the Tool that writes one: each becomes a Node                   to_nodes/, pages/
4  what would change?     the Brain is asked and writes nothing. Anna reads: «+ Notes: "Memo" (kind:Memo)»  send/
5  Anna says it again     with the number of what was shown, and presses yes on the Brain's own page        send/
6  it is written          all of it or nothing                                                              the Brain
```

If something else would happen by now than Anna was shown, it is refused, and Anna looks again.

Carl changes Notes and forgets to give it a new number: the installer takes the next one itself. When the new Notes turns out bad, Anna says `back Notes@1.0.0`. The **Brain** kept that version whole, so nobody
needs Carl's old folder.

## The files

- [pkg.py](pkg.py): **the command** a person types. All begins here.
- [install.py](install.py): **from the folders to one request**: which **Packages** they stand on, in what order, under which number. And the way back: one request for an earlier version, which the
  **Brain** kept.

And the folders, each leaning only on those before it:

- [words/](words/README.md): **the words a Package is written in**. Read this to write one.
- [read/](read/README.md): **what a folder says**, and whether something is in it that nobody should get.
- [to_nodes/](to_nodes/README.md): **each word becomes a Node**.
- [pages/](pages/README.md): **its pages**, and that none of them tells somebody else who reads it.
- [send/](send/README.md): **the way to the Brain** and its answer in plain words.

## What always holds

- **Nothing of a Package is run**, here or in the **Brain**. It is read as a text. What is not one of the [words](words/README.md) is refused, with the file and the line.
- **What is installed fits what is there.** The **Packages** it stands on are read from the files the **Brain** keeps, never from a folder that happens to lie near.
- **The same folder gives the same Nodes** under the same names, on every machine. So a second install changes nothing.
- **The Brain checks all of it again itself.** Asked here is what the author can mend, so that it is told with the file and the line, and what the **Brain** cannot see.

## Doors

### The command

`python3 -m installer.pkg <verb> <what>… --brain <address>`. The head of [pkg.py](pkg.py) says what each verb does, what may be said with it and how it ends; called without a verb, it prints that.

### What it refuses with

`Refused(reason, why, where, answer)`: a word, one plain sentence, the file and the line, and what would change when that is why the **Brain** says no.

| `reason` | When |
|---|---|
| `miswritten` | a word says what it may not |
| `missing` | a folder, a file, a **Package**, or a name that another **Package** should have |
| `unsafe` | the address of a person, a key or a token; a link that leads out of the folder; a program or a strange address in a page |
| `circle` | **Packages** that stand on each other in a circle |
| `not_sent` | the request never left this machine |
| `no_answer` | no whole answer came. After a write it is not known whether it was done, and `why` says so |

Any other is the **Brain**'s own, handed on as it came: [shared/contracts/package](../shared/contracts/package/README.md).

### For the tests

They lie in `tests/`: one file for each contract, for reading, for sending and for what a **Package** becomes; [notes.py](tests/notes.py) is the made-up **Package** they use.

| Door | Gives |
|---|---|
| `build(folders, used)` in pkg.py | the request, as `build` shows it |
| `nodes_of(package, used)` in install.py | all **Nodes** of one **Package** |
