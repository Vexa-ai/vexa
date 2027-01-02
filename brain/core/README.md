# The core

Stores what people and programs write, decides who sees and changes it, and does the work that needs no person. It does not know what a meeting or a deal is: **Packages** bring that.

- **Concern:** to keep what people and programs write, for those who may see it.
- **Without it:** there is no **Brain**: every agent, the [installer](../installer/README.md) and every page would have nothing to ask.
- **With the others:** people, agents and the installer come in like anybody else, through [edge](../edge/README.md) or from inside; they are no part of the core. What both sides
  must know stands in the [contracts](../shared/contracts/README.md).
- **Tried alone:** [tests](tests/README.md) start the whole core with nothing else of ours around it; what comes with real **Packages**, an agent or other services is tried there too, with a stand-in for the services. Each folder below has tests of its own.

Each folder and each file has one concern, and each rule stands once: [how it is written](../README.md#how-it-is-written).

## Anna closes a task

Anna presses «done» on a task. Boris has the page of that task open, and sees it at once:

```
1  a request comes from Anna's browser: is it Anna?                    api/server, api/signin
2  the button is a Tool of a Package: what does it say?                api/tools, api/steps, api/language
3  one write is opened, in Anna's name                                 api/request
4  may Anna change this task?                                          sql/access       the database decides, not the API
5  the new text is written, and a Fact: who, when, what it was before  sql/nodes, sql/tables
6  whoever waits hears that something is new: the page of Boris        api/changes
7  an Automation begins by it, in the name of its own Account          api/runs         again by steps 3 to 5
```

Had the task not been Anna's to change, it would end at 4, whatever the program in front of the database believes.

## The folders

From the most important to the least: when one is wrong, those after it are wrong too.

**[sql](sql/README.md)**: the truth, and every rule about who may. It needs nothing else. Read these first:

- [tables](sql/tables/README.md): **what is remembered**. `node`, `link` and `fact` are the truth; nine more make that quick or safe, or keep the **Brain**'s own work.
- [access](sql/access/README.md): **who sees a Node and who changes it**. Nobody goes round it.
- [nodes](sql/nodes/README.md): **how a Node is made and changed**, and leaves a **Fact** each time. [life](sql/life/README.md): how one ends and comes back.
- [packages](sql/packages/README.md): **what a Package brings, and how it is put in**: all at once, or not at all.
- [erase](sql/erase/README.md): **what goes with a person**, and what stays with others.
- [reading](sql/reading/README.md): finding and counting. [work](sql/work/README.md): how **Runs** and **Jobs** wait and are taken, and the **Limits**.
- [create](sql/create/README.md): how a database is made, and brought to a newer version. [health](sql/health/README.md): is this **Brain** well.

**[api](api/README.md)**: the program around it. It finds out who asks, says so to the database, and does the rest as that one.

- Who comes in: [server](api/server/README.md), [signin](api/signin/README.md), [keys](api/keys/README.md), [mcp](api/mcp/README.md) for **Agents**, [guests](api/guests/README.md) for whoever was shown a **Site**; [request](api/request/README.md): what every call carries.
- What one does there: [nodes](api/nodes/README.md), [tools](api/tools/README.md), [steps](api/steps/README.md), [changes](api/changes/README.md), and [language](api/language/README.md), in which a **Package** says what shall happen.
- What is done without a person: [runs](api/runs/README.md). A **Worker** does one **Step** after another; when it dies half way, another goes on after the last one done.
- Other services: [connections](api/connections/README.md), by the [Broker](../../broker/README.md), which holds the keys. Leaving: [erase](api/erase/README.md).

**[move](move/README.md)** brings an older **Brain** into a new one, and goes when that is done. **[tests](tests/README.md)** try all of it at once, from a request to the row and back.

## What always holds

- **The database decides**, and no program in front of it can go round the answer.
- **All is kept in one way.** An **Account**, a **Group**, a **Collection** and a **Package** are **Nodes** too, and a **Right** is a **Link** from an **Account** to a **Group**. So each is found in the same way and has its history.
- **All Accounts are alike.** Whoever keeps a **Group** decides about it, and «all» is a **Group** like any other.
- **No code of a Package runs here.** It is data, and whoever reads it knows all it will ever do.
- **No key to a person's mail or calendar is here.**

In bold are the words of [words.md](../words.md).
