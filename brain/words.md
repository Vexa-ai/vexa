# The words

Every word of the **Brain**, once. One word means one thing, and one thing has one word: in the tables, the code, the API and on every page. A new word comes here before it is used anywhere, and
only when nothing here will do.

In brackets stands how the code writes it, where that is not plain from the word.

## The six everything stands on

**Node**, **Account**, **Group**, **Right**, **Package**, **Collection**: what each is, the [first page](README.md#six-words) says, and what holds of it, [access](core/sql/access/README.md).

## What is stored

- **Link**: how two **Nodes** are tied. A **Right** is a **Link**, and so is being in a **Group**.
- **Fact**: what happened to a **Node**: who, when, what. It is added and never changed.
- **Kind**: what a **Node** must look like. A few the **Brain** itself knows ([list](shared/contracts/api/kinds.json)); a **Package** brings all others.
- **Type**: how a **Node** of a **Kind** is read and drawn: its page, its list, the buttons of its **Flow** (`Type`). An install writes one for each **Kind**.
- **Flow**: the stages a **Node** of a **Kind** goes through.
- **Name**: what a **Node** is called inside one **Group**, or for one **Account**, so that the same one is found again and not made twice (`key` in the API).
- **Version**: how a **Node** stood after a change (`rev`, counted from 1); of a **Package**, what was put in at one time.
- **Owner**: the **Account** a **Node** belongs to, and with which it goes.
- **«All»**: the **Group** everybody is in but a **Guest** (`all`).
- **Keeper**: an **Account** that decides about a **Group**: who comes in, what is installed. Whoever keeps «all» keeps the **Brain**.
- **User**: the **Account** of a person who signs in (`User`). Somebody we only deal with is none: a **Package** brings a **Kind** for them.
- **Guest**: who that is [access](core/sql/access/README.md#groups-and-who-keeps-one) says. Here also whoever opens a **Site** by its link, and sees only that.
- **Site**: pages somebody made for others, with the questions that stand on them (`Site`). A guest gets the answers to these questions and never a whole **Node**.
- **Shown in**: a **Link** from a **Node** to the **Site** it was put into. It gives no **Right** (`shown_in`).
- **Brings**: what a kind of **Link** does that lets a **Node** come along with the one it leads to: an article with its category (`brings`).
- **Inside only**: a mark on a **Node**. Neither it nor anything that lies in it goes out by a **Site** (`inside_only`).
- **Own Collection**: one that every **Group**, or every person, has for itself under one name.
- **Setting**: what can be set without a new version of the **Brain**.
- **Limit**: a **Setting** past which the **Brain** refuses.
- **Term**: how long something is kept before it goes by itself.
- **Setup**: a **Package** in force at a **Group**: the **Node** that holds what it brought there.

## What is done

- **Tool**: what an **Account** can do with the **Node** it has open.
- **Automation**: what is done by itself, in the name of an **Account**.
- **Trigger**: what begins an **Automation**: something that happened to a **Node**, or the clock (`trigger`).
- **Condition**: what must hold for a **Tool** to be offered, a **Step** to be done or a **Node** to be found.
- **Step**: one thing that a **Tool** or an **Automation** does.
- **Run**: one time an **Automation** is done.
- **Confirm page**: where a person says yes themselves, so that no program can do it for them.
- **Waiting**: a **Node** that holds what waits for such a yes (`Waiting`).
- **Program**: something that a person let act for them, with an **Account** of its own.
- **Agent**: a program that works with a model.
- **Job**: a piece of work for an **Agent**. A **Package** says which of its **Kinds** are such work, and how it is done.
- **Session**: what an **Agent** has open while it works.
- **Login**: a person signed in in a browser.
- **Key**: what a program shows to be let in. It says whose it is, what it opens and until when. One made on the machine itself is a **machine key**.
- **Install**: to put a **Package** in force, bring back an earlier version of it, or take it away.
- **Erase**: a person takes themselves and all that is theirs alone out of the **Brain**, for good. Anything else only **ends**: lists leave it out, and it can be brought back.

## What is outside

- **Connection**: an outside service, as the **Brain** asks it.
- **Grant**: what a person let the **Brain** do in their name, at a service or by an **Agent**, and until when.
- **Mapping**: how the answer of a service becomes **Nodes**.
- **Event**: what a service sends by itself. It becomes a **Fact** (of the kind `hook`).
- **Hook**: where a service sends its **Events**, and how each proves that it is from there (`hook` of a **Connection**).
- **Sensor**: a program that looks by itself what is new at a service. This **Brain** has none, for its **Automations** do that; the **Broker** serves those of the **Brain** before it (`sensors`).

## What people see

- **Panel**: what a person has before them in the browser. A **Package** draws it.
- **Contribution**: what a **Package** adds to the menu or to the page of another's **Kind** (`Contribution`).

The words in which somebody writes a **Package**, those of fields and forms too, stand in [installer/words](installer/words/README.md); those of conditions and values in
[the language](core/api/language/README.md).

## The programs

- **Brain**: all of them together with what they hold.
- **Core**: the database and the **API**; what may never be wrong.
- **API**: the program around the database. People, programs and **Agents** all come through it.
- **Worker**: the part of the **API** that does the **Runs**, and what is due by the clock.
- **Edge**: the one door from the internet.
- **Broker**: the program that holds the keys to outside services, and asks them.
- **Installer**: the program that puts **Packages** in.

## Words of this repository

- **Door**: what a folder lets others call. It stands on the page of the folder, under «Doors».
- **Contract**: what two parts promised each other: a form, and examples that both run.
- **Stand-in**: what takes the place of the other part in a test, and says only what the **Contract** says.
- **Upgrade step**: what brings a database from one version of the **Brain** to the next.
- **Form of the database**: which tables it has. No upgrade step leads from one form to another; [move](core/move/README.md) does.

Tables have names of their own, such as `inside` and `mark`. Nobody who uses the **Brain** meets them; they stand in [tables](core/sql/tables/README.md).
