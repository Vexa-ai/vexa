# to_nodes

Each word of a **Package** becomes a **Node**. This is all an install writes, so it is all a **Package** does.

- **Concern:** which **Nodes** the words of a **Package** become.
- **Without it:** the **Brain** would have to understand the files of a **Package**, and the author would hear of a mistake with no file and no line.
- **With the others:** it takes what [read](../read/README.md) gives. [pages](../pages/README.md) asks it what there is, and [install.py](../install.py) takes the **Nodes**.
- **Tried alone:** [its test](../tests/test_to_nodes.py) reads the made-up Notes and looks at the **Nodes**, with no **Brain**. What stands before it, read and the language of the core, is there as it is and not played.

## What becomes of Notes

Notes says there is a Memo with one field, a **Flow** from a draft to a memo that was sent, and a **Tool** that writes one:

```
class Memo(Kind)        kind:Memo                  by it the Brain checks each Memo that is written        kind.py, field.py
                        type:Memo                  by it a page and an agent read one                      kind.py
class Note(Flow)        in kind:Memo: the stages, and from which to which                                  flow.py
                        tool:notes/send_note       a Tool for each move, without anybody writing it        flow.py
class AddMemo(Tool)     tool:notes/add_memo        what an agent fills in, and the Steps it does           tool.py, step.py
class About(Link)       link:notes/about           what a Memo is about                                    link.py
```

Each name begins with what it is and whose it is, and says no version. So the next Notes writes the same **Nodes** again, and an earlier one can come back as it was.

Boris opens a Memo, Carl changes it meanwhile, and Boris sends it off changed too. Carl's words would be gone. So each **Tool** that changes a **Node** asks for the version that was read, and the **Brain** refuses
an older one. The author of Notes does not write this: [tool_steps.py](tool_steps.py) puts it in.

## The files

Read these three with care:

- [package.py](package.py): **the whole Package**, word by word, in the order the **Nodes** are written.
- [names.py](names.py): **what each Node is called**, and what a name in a **Package** stands for.
- [step.py](step.py): **what is to be done**, said in the language of the **Brain**: a value, a condition, a **Step**.

What there is:

- [kind.py](kind.py): a **Kind**. [field.py](field.py): what one field may hold. [flow.py](flow.py): its stages.
- [link.py](link.py): a **Link**, and which **Kinds** it ties.
- [who_writes.py](who_writes.py): **what only some Tools write**: a **Fact** of a name, and the **Nodes** of a **Kind**, such as an invoice that only «Make an invoice» writes. What a person confirms is of such a **Kind**.
- [group.py](group.py): a **Group** and a **Collection** that come along.

What is done:

- [tool.py](tool.py), [tool_steps.py](tool_steps.py): a **Tool**, and by which version it changes something.
- [automation.py](automation.py), [trigger.py](trigger.py): an **Automation**, and what begins it.
- [connection.py](connection.py): an outside service, and how its answer becomes **Nodes**.

What comes along:

- [setting.py](setting.py): **what people may set**, and by which name the **Brain** knows it.
- [declaration.py](declaration.py): what the **Package** tells the **Brain** of itself. [files.py](files.py): files that are served at an address.
- [outline.py](outline.py): **many Nodes out of one indented text**, a line each.
- [only_one.py](only_one.py): **what only one may have**: two **Packages** of one request never bring the same **Kind**, **Tool** or number of a **Link**.

And [check.py](check.py): asks the **Brain**'s own language, and the forms of [shared/contracts](../../shared/contracts/README.md), whether it is written correctly.

## What always holds

- **A Package gives nobody a Right** on what people write. All it brings stands in the **Group** where it is installed, and whoever is there sees it. A **Package** for some is installed at their **Group**.
- **Its Automations have a Right only in a closed Group that it brings**, `members = [own_identity()]`. Its Collections, its **Mappings** and the **Connections** they hear lie in that one too: there they read and
  change as themselves. What they do for a person they do by that person's **Grant**. No person is in such a **Group**.
- **What the author can mend in the text is refused here first**, with the file and the line. What slips through the **Brain** refuses, and what depends on what is there already only the look says.
- A name written as a text, `"Book"` in place of `Book`, is not judged where a **Kind** may be of a **Package** this one does not stand on. A mark, `"@seed:notes:writers"`, and what a list of work or of what waits names,
  is of this **Package** or of one it uses.

## Doors

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `to_nodes` in package.py | `names: Names, drawn: dict, added: list[dict]`: the last two are what `drawn` of [pages/](../pages/README.md) gives | `list[dict]`: the **Nodes**, in the order they are written, each as [shared/contracts/package](../../shared/contracts/package/README.md) has it | `miswritten` with the file and the line; `missing` for a name that is nowhere |

For [pages/](../pages/README.md), which stands above, and the last also for [send/](../send/README.md):

| Door | Gives |
|---|---|
| `Names(package, used: dict[str, Package])` in names.py | what a name in this **Package**, or in those it stands on, stands for: `word`, `node_name`, `mark`, `kind`, `kind_called` |
| `node(name, body, inside, links, literal)`, `SETUP` in names.py | one **Node** in the form of the contract; the mark of the **Package** it is filed in |
| `snake`, `hyphenated` in names.py | `AddMemo` as `add_memo` and as `add-memo` |
| `whole(name, names, at)` in kind.py | a **Kind** with all it has, by its own lines, by `Named` and by its **Flow**: `word`, `fields`, `relations` |
| `names_of(word)` in link.py | by which names the **Brain** knows this **Link**: one, or several when it is made of the **Brain**'s own |
| `tools_of(names)` in flow.py | by which names the **Brain** knows the **Tools** of this **Package** and of those it uses |
| `refuse_misfit(contract, name, value, whose)`, `brains_own()`, `of_contract(path)` in check.py | refuses what does not have this form of a contract; the **Kinds** no **Package** may bring; what a file of [shared/contracts](../../shared/contracts/README.md) says |

For [install.py](../install.py): `refuse_second(packages: list[Names])` in only_one.py refuses the second of what only one may have.

For the tests: `checked(body, word)` in check.py gives back what was put in, or refuses it.
