# database

The database for a test, three ways: a stand-in that answers by the examples, a real one that is new and empty, and a story played on that.

- **Concern:** a database for a test that has none.
- **Without it:** core/api could be tried only beside a PostgreSQL, and each test of `core/sql` would make a database and people of its own.
- **With the others:** the tests of `core/api` take the stand-in, those of `core/sql` the real one. It reads the examples of the contract [database](../../contracts/database/README.md), takes the people and the **Nodes** of
  [stand](../README.md), and loads `core/sql`.
- **Tried alone:** the stand-in answers all examples of its contract, in [tests/](tests/test_contract_database.py), with nothing else there. The real one needs a PostgreSQL.

## The files

- [stand_in.py](stand_in.py): **the stand-in**. [names.py](names.py) turns the names in the examples, such as Anna, into ids and back.
- [real.py](real.py): **a real one**, new and empty but for the people and two **Nodes**.
- [story.py](story.py): **a story**, read from a text and played on a real one.

## Doors

### The stand-in

`StandInDatabase(**told)` stands in the place `database` of `core/api/request/outside.py`: core/api is tried on it without PostgreSQL. `told`: `{function: its rows, or a function of its arguments that gives
rows or raises Refused}`. What was not told it answers by the examples, as they say after what was done before. A test whose database keeps something makes a class of this one, with a method for each function it answers.
A statement on a table is told as `insert_link`, `update_node` or `select_fact`, and is given its values in their order; one that `tables` of the contract does not allow stops the test.

| Name | Gives |
|---|---|
| `.connection(seconds)`, `.own_connection()` | as much of a connection of [postgres](../../postgres/README.md) as core/api uses. A write inside a write stops the test |
| `.asked` | `list` of (function, arguments, who acted) |
| `.was_asked(function)` | `list` of the arguments, by name, of each call of this function |
| `.acted` | `list` of what was said of who acts, once for each write, with the names of `core_act_as` |
| `.kept` | the test's own: a write that fails leaves it as it was |
| `.before` | what counts as done before, in the form of `first` of the examples. A test may add to it |
| `Refused(code, constraint=None, detail=None, says="refused")` | a `postgres.Error`, as when one of our functions refuses |

### The real one

It needs a PostgreSQL, whose place `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` say. It runs on a server for trials, never on a machine somebody works at.

| Name | Takes | Gives |
|---|---|---|
| `fresh(name, up_to=None)` | `name: str`, `up_to`: a folder of `core/sql/create/order`, or all | `Database`, with the people, their **Rights**, Plan and Handbook in it. Nothing above that folder is loaded, so a folder is tried alone; of what the API may do it may then do what is there |
| `Database.as_caller(account, **said)` | the words of `core_act_as` in [nodes](../../../core/sql/nodes/README.md); `through` is `browser` when nothing else is said | a block: one write, as the API makes it |
| `Database.as_nobody_said()` | | the same, and nobody says who acts |
| `Database.owner` | | a connection past all rules, to put things there and to look |
| `Database.installs_work(says)` | `says: dict`, the value of a `work:` declaration | nothing: from now on such **Nodes** are work, as a **Package** at «all» would say it, with the **Kind** of what was asked for, and that what a person says of it is decided. It goes past every guard, for a story that is not about installing |
| `Database.lets(who, right, node)`, `.lets_no_more(who, node)` | the ids; `right`: a word of the rules | nothing: who may see or change this one **Node** from now on, and no more. Whether anybody may say so is not asked |
| `Database.together(jobs)` | `list[Callable]` | `list`: what each gave or raised. All begin at one moment |
| `play(story, verbs, begin, up_to=None)` | `story: Path`, `verbs: {pattern: function(world, who, *parts)}`, `begin(database) -> world` | how many lines came out otherwise |

`verbs` says how each thing in the middle is done; what may stand at the end of a line, [A story](../README.md#a-story) says.
