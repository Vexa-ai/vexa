# schema

Five checks on what a package's Types say, and one command that moves what records say in old fields to a Type's new shape.

## Why it exists

A record says a thing once, and what it says about another record is a link: then a changed name or a moved record is right everywhere.
Nothing in a brain stops a package from keeping a copy instead. The checks show it when the package is installed, as a signal: they
refuse nothing, change no record and ask no brain.

```python
class Loan(Node):
    """A book lent."""
    book = Relation("Book", via=About)
    remark = Field(max=300, text="why")

    class Meta:
        requires = ["book"]
```

`text=` is `"source"`, `"written"` or `"why"`; a Type's Meta says `requires = [<its relations>]` or `stands_alone = "<why>"`. All three
are read by the checks only and are in no compiled record. `checks.py` says what each check looks for, and what it cannot know.

A packages folder keeps its ceilings in `schema-ceilings.json`, beside the packages. An install says one line for each package:

    schema sample: text 1 · link 0 · needs 1 · next 0 · words 0 · above the ceiling: text Book.story

It says so only where the packages folder keeps ceilings, and logs nothing of it. `python3 -m pkg.moves checks` says it of any folder.

## Old values, moved to a new shape

When a release gives a Type a new shape, its records still hold their values in the old one. A plan file says what goes where:

```json
{"type": "Shop",
 "steps": [{"name": "town", "verb": "to-link", "move": {"type": "Shop", "field": "town", "target": "Town", "by": ["name"], "link": 181}},
           {"name": "page", "verb": "to-record", "move": {"type": "Shop", "field": "website", "make": "Page", "as": "url", "link": 179}},
           {"name": "staff", "verb": "to-fact", "move": {"type": "Shop", "field": "staff", "fact": "headcount", "as": "count"}},
           {"name": "remark", "verb": "to-field", "move": {"type": "Shop", "field": "note", "to": "remark"}}],
 "stays": {"stage": "no page shows it"}}
```

- `to-link`: a field that holds a record's id, key or name becomes a link. It gives nobody sight of a record: a link is shown only to a
  person who may see both ends. A match by name counts only between records of one collection.
- `to-record`: one record is made for each value, linked, and filed only where the old record is filed.
- `to-fact`: the value is written as a fact on the same record, for whoever may see the record. One that has another fact of that kind is
  left, since a page shows the newest one.
- `to-field`: the values of a renamed field, whose old name the release keeps in `retired_fields`, move to its new name.

The file belongs to the package whose Type it is of. `python3 -m pkg.moves moves <plan file> look --at <folder>` makes the dry run of every
step; `left` lists the values with no sure match; `write` does it (`--first 20` for a first look in the brain); `check` says whether
anything is left to write and whether every old field is still held by as many records; `back` undoes it, the last step first, and names
the facts and the made records that stay. It pauses between requests and stops by itself when the brain answers late, and the same command
goes on from there. Every old value stays in its field, but for a renamed one.

Only the records that the person who runs it may see and change are moved, and only that person goes on with a look they made. Every
Automation that a write or its way back can set off has to be named in `--automations` first; one whose name has a comma in it cannot be
named there: rename it first. The folder holds the records' values and is never inside a git work tree. `moves.py` and the four files of
the verbs say the rest.

## The tree

```
schema/
  checks.py      the five checks, from a compiled package alone
  ceilings.py    what was found beside the ceilings: the line, and the file as it may be now
  moves.py       the command: every move of one Type, from a plan file: look, left, write, check, back
  to_link.py     a field that holds a record's id, key or name -> a link
  to_field.py    a renamed field's values -> its new name
  to_fact.py     a value -> a fact on the same record
  to_record.py   values -> a record of their own, linked to this one
  sent.py        what a step's writes sent and what came of it: so the way back undoes that and nothing else
  automations.py which Automations a move or its way back sets off; each has to be named first
  records.py     what the mover reads and writes: the brain's records, whole, and a batch with its receipt
  __main__.py    python3 -m pkg.moves checks | ceilings | moves
```

## Also in this folder

- `batches.py` How a mover goes over the lines of a dry run's file: in small batches, each worked out again just before, what is done said even when it
