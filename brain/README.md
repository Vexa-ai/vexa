# The Brain

Keeps what a group of people knows and does, and decides who may see it. People use it in a browser, agents such as Claude over MCP, programs over HTTP. The same rules hold for all
three, because one place decides: the database.

For example, Anna writes a note and shares it with her **Group**. Everybody in it finds the note, and so does an agent that one of them let in. To anybody else the note is not there, and an
**Automation** that runs at night in Anna's name can do no more than Anna.

## Six words

- **Node**: Everything the **Brain** holds. It stands in one **Group** and may lie in others.
- **Account**: A person, an agent or a service outside. Each stands in a closed **Group** of its own, an agent in one inside that of its person, and is seen where it was given a **Right**, but not in the whole **Brain**.
- **Group**: **Accounts** and other **Groups** together, open or closed. Whoever makes it keeps it. The outermost is the whole **Brain**.
- **Right**: See reads. Change writes. Keep decides who may do what. Each holds the one before it.
- **Package**: Kinds of **Nodes**, with their **Tools**, **Automations** and **Settings**. Where it is put on it works for somebody, and never keeps.
- **Collection**: A **Node** that gathers other **Nodes**. Everybody finds in it what they see in the **Groups**.

What follows from them for who may do what is in [access](core/sql/access/README.md). What the **Brain** is used for, be it meetings, deals or a wiki, comes with **Packages**, and the core knows none of them by name. All other words are
said by these six, each once, in [words.md](words.md).

## How it stands together

```
people, programs, agents ──> edge ──> the API and its Worker ──> PostgreSQL decides who sees and changes what
                                          │        ▲
                                          │        └── the installer, an agent beside it: by the same addresses as anybody
                                          └──> the Broker ──> mail, calendars, models
```

Each part leans only on those above it in this list:

| Folder | What it is |
|---|---|
| [shared/contracts](shared/contracts/README.md) | what the parts promised each other, with examples that both sides run |
| [core/sql](core/sql/README.md) | the truth: the database stores everything, and decides who sees and changes |
| [core/api](core/api/README.md) | who is asking, and what they may ask for; and the **Worker**, for what is done without a person |
| [installer](installer/README.md) | puts **Packages** in. A **Package** is data: it is read, and never run. None is here: each lives in a repository of its own |

How access works from the ground up is in [access](core/sql/access/README.md).

Beside them stand two programs of their own. [Edge](edge/README.md) is the one door from the internet. The [Broker](../broker/README.md) holds the keys to people's other services, so that no key is ever
where **Automations** and agents run.

[shared](shared/README.md) has what is needed to build, install, check and measure all of it. [core](core/README.md) tells how the core works, from the most important part to the least.

## Install it

**On one machine**, with Docker Compose 2.20 or later, from a clone of this repository:

```bash
brain/shared/deploy/compose/brain install you@example.com
```

It makes every key on this machine, a PostgreSQL, the API and **Edge**, and says where the **Brain** answers. Then:

1. Sign in as that address: `./brain signin-link`, in the folder `compose`, prints a link. Whoever proves the address first keeps the **Brain**.
2. Put in what people will see: `./brain packages <folder>...`. Without any **Package** the **Brain** stands empty and is reached by `/mcp` and the API alone.

There is no **Broker** and no confirm page this way, so no outside service. [compose](shared/deploy/compose/README.md) tells the rest: another address, signing in with Google, a copy, a newer version, taking it away.

**In a cluster**, with Helm: [the chart](shared/deploy/helm/charts/brain/README.md). **What every install must see to**, the way back too: [deploy](shared/deploy/README.md).

Which images it takes stands in `shared/deploy/compose/images.env`. A release writes them there. Until one has, build your own, in `brain/`, and name them:

```bash
docker build -f shared/deploy/images/Dockerfile --build-arg BRAIN_BUILD=try -t brain:try .
docker build -f edge/image -t brain-edge:try edge
BRAIN_IMAGE_OVERRIDE=brain:try EDGE_IMAGE_OVERRIDE=brain-edge:try shared/deploy/compose/brain install you@example.com
```

**A Brain of version 1.6** has other tables, and is not upgraded: [move](core/move/README.md) brings what it holds into a new one, and leaves the old one whole.

## Let an agent in

A **Package** may ask for work that a model does, such as «Write a summary». That is a **Job**, and it waits until an agent takes it. No agent is in this repository. There are two ways to have one:

- **A person's own**, such as Claude. They add `https://<your Brain>/mcp` there, sign in, and let it change something. Then they give it the link of the job: it takes the job, works as that person, and says what came of it. It thinks
  with its own model, so this needs no **Broker**. A program of theirs may also ask at `/v1/job` what waits for them.
- **One beside the Brain, for everybody.** Whoever runs the **Brain** starts it inside, and makes its key: `python -B -m core.api.server.command key --what agent --days 15 --into <file>`. It opens `/v1/job`, and only from inside.
  It asks the model that each person chose, through the **Broker**: without one no job is given to it.

How an agent takes a job, works and reports stands in the contract [jobs](shared/contracts/jobs/README.md). [shared/stand/agent.py](shared/stand/agent.py) does one in a hundred lines, to begin from. Until an agent comes, the job waits and nothing is lost.

## How it is written

This holds for every folder and every file here, always:

- **One concern.** A folder is for one thing, and so is each file in it. [tables.sql](core/sql/tables/tables.sql) has all the tables, [rules.sql](core/sql/access/rules.sql) every rule about who may do what. A concern that
  spreads into a second file is a fault, also when everything works.
- **Each earns its place.** The page of a folder says what it is for, what would be missing without it, and how it works with the others; and the same of each file. What cannot say so is taken out.
- **It can be taken out and tried alone.** That is what one concern is for: the folder is taken, what it asks of others is played to it, and its tests run with nothing else there. So all
  of them can be tried at the same time, and none waits for another.
- **A contract is the only way between two parts.** What they ask of each other and what comes back stands in one [contract](shared/contracts/README.md), the source of truth for both, and there is no other way in.
  Each contract has its examples, taken and refused. Both sides run them, and from them is made what [stands in](shared/stand/README.md) for a part that is not there.
- **One source of truth.** Each rule, fact and form stands in one place. Everything else asks there, or is made from it by a tool and compared with it. Nothing is said a second time by hand.
- **No special cases.** When a rule does not fit, the rule is changed, and never gone round.
- **As little as possible.** As few words, rules, files and lines as will do. What can be left out is left out, and a new one of the six words above needs a reason.

`shared/checks/one-concern`, `one-place-for-rights` and `twice` look for what belongs to one file and stands in another. They know only what has a form they can see: the rest is for whoever reads the change.

## Change it

1. Read the page of the folder you change. What others may call stands there under «Doors», and nothing else may be called.
2. A word that is not in [words.md](words.md) goes there first. What two parts promised each other is changed in its [contract](shared/contracts/README.md) first.
3. A change of `core/sql` needs an [upgrade step](core/sql/create/upgrades/README.md), once the first **Brain** of this form is released.
4. `shared/checks/check` says whether it is sound, `shared/checks/check release` whether it may go to people. [checks](shared/checks/README.md) says what each looks at and what it needs.

## What it does not do

- **It never deletes what people wrote**, but when a person erases themselves, or a **Kind** says how long its **Nodes** are kept. Everything else ends, and can be brought back.
- **It has no administrator of another sort.** Whoever keeps the **Group** «all» keeps the **Brain**, by the same rules as in any **Group**.
- **It runs no code of a Package**, in the core or in the installer. A page of a **Package** is drawn in the browser.
