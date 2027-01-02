# contracts

What the parts of the **Brain** promised each other, and what the **Brain** promised whoever calls it.

- **Concern:** what one part promised another.
- **Without it:** each part would pass its own tests, and at a customer they would not understand each other.
- **With the others:** it asks nobody. Every part reads it, the tests of both sides run its examples, and [stand](../stand/README.md) is made from it.
- **Tried alone:** `shared/checks/examples` holds each example against its form, and needs nothing but Python with `jsonschema` and `referencing`.

## Boris renames a field

An **Agent** asks for a job and is given one. The two programs are written by two people, and each is tried without the other:

```
1  jobs/jobs.schema.json          a job has a title, and what it is about                 the form
2  jobs/golden/job.json           «a job that ends by itself», with all its fields       an example
3  a test of core/api/tools       does the Brain give a job of this form?                one side
4  a test of the Agent            does the Agent get on with it?                         the other side
```

Boris calls the title a name, in the **Brain** alone. His own tests would be green, and at a customer every **Agent** would stop. Here test 3 is red at once: the example still says `title`.
So Boris changes the form and the example first, and then `shared/checks/examples` says which side does not keep them yet.

What stands in for the other part in all other tests answers from the same examples, and stops the test at a question that no example asks. So it cannot say yes where the real one says no.

## The files

| Contract | What it is about | Who keeps it |
|---|---|---|
| [api](api/README.md) | **what the Brain is asked over HTTP**, and who may come | `core/api/server`, and whoever calls |
| [database](database/README.md) | **what the API may ask of the database**, and what whoever puts a Brain up may | `core/api`, `shared/deploy/run` and `core/sql` |
| [fact](fact/README.md) | **the Facts the Brain writes itself** | whoever writes one, and whoever reads the history |
| [language](language/README.md) | **how a Tool, an Automation and a Mapping are written** | `installer`, `core/api/language`, `core/sql/reading` |
| [package](package/README.md) | **an install**: what is in force, what would change, put it in | `installer` and `core/sql/packages` |
| [page](page/README.md) | **what a Package puts into the panel**: a line of the menu, a part of another's page, and which addresses may stand in one | `installer` |
| [jobs](jobs/README.md) | **how an Agent takes a Job**, does it and gives it back | `core/api/tools`, and whoever writes an **Agent** |
| [broker](broker/README.md) | **how an outside service and a model are asked**, and how an **Event** comes in | `core/api/connections` and the **Broker** |

- Each is a folder with a page, its forms (`<what>.schema.json`, JSON Schema 2020-12) and its examples (`golden/`).
- [sides.json](sides.json): **which folders stand on each side**, and what stands in for one.
- [examples.py](examples.py): **runs the examples**, on either side and on what stands in for it.

## What always holds

- No contract is empty: it has a page, a form, an example that is taken and one that is refused.
- An example is there for a fault that no other example shows, and some side runs it. A side that nobody asks, as whoever writes a **Fact**, shows what it really wrote instead.
- All in it is made up: no real person, company, address or key.
- One thing is said in one place. A form of another contract is named, not copied.
- **What breaks nobody** keeps the version: a field that may be left out, a new address, a new word that readers pass over. **What goes, or means something else,** is a new version, and the old one stays
  until nobody asks by it.
- How much a caller may do stands in no contract. Those are **Settings**, in [core/sql/nodes](../../core/sql/nodes/README.md).
- Once all are agreed, `shared/checks/sealed write` writes a mark for each contract, for `sides.json` and for `examples.py`. From then on a contract that changed without its mark is red. Until then no image can be built.

## Doors

An example, alone in a file or in a list: `{"title", "schema": "<file>#/$defs/<form>", "verdict": "accept" | "refuse", "value", "why"?}`. `why` says what is wrong with a refused one. A question with its answer
is one example: `value` is `{"asks", "answers"}`. A no is an answer too, so its verdict is `accept`. `"?"` stands for any value.

Each side calls these in `tests/test_contract_<contract>.py` with its folder as `side`, and what stands in for it with `double`:

| Door | Who calls it | What it does |
|---|---|---|
| `run(contract, side, take, *forms)` | the side that answers, or reads a form | gives each question or value to the side's own code and compares, field for field |
| `ask(contract, side, do, *forms)` | the side that asks | looks whether the side's own code asks just this, and gets on with the answer |
| `wrote(contract, side, form, values)` | the side that writes and is asked nothing | looks whether all it really wrote is of the form |
| `answer(contract, asks, *forms)` | a double | the answer of the contract. `NotInContract` for any other question: the test stops there |
| `of(contract, *forms)`, `fits(contract, form, value, any_fits=False)`, `same(said, got)` | the checks, and a test that takes them one by one | the examples; what is wrong with a value by its form; whether an answer is the one that is meant |
| `address_of(asks)`, `misfits(contract, value, got)` | the same, for `api` | the line of `addresses.json` that a question goes to; what is wrong with an answer by the form that stands there |
