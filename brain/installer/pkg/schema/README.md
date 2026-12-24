# schema

Five checks on what a package's Types say, and the mover that turns a field into a link.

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

It says so only where the packages folder keeps ceilings, and logs nothing of it. `python3 -m pkg.schema checks` says it of any folder.

## The mover

`python3 -m pkg.schema to-link` turns a field that holds a record's id, key or name into a link: a dry run into a file first, then
`--write` of that file. `to_link.py` says how, what it leaves, and what a run cannot know. In short:

- It writes the links, and with `--clear` takes the value out of the field. It writes no fact, and gives nobody sight of a record: a
  link is shown only to a person who may see both ends.
- The old value stays in the core's own history, for those who may change the record. So does each link it made: the person who ran it
  reads both ends in their own receipts; somebody else needs the right to change the record and sight of the target.
- Never `--clear` a field that an automation or a filing reads. The brain refuses it only for a required field of a strict Type.

## The tree

```
schema/
  checks.py      the five checks, from a compiled package alone
  ceilings.py    what was found beside the ceilings: the line, and the file as it may be now
  to_link.py     a field that holds a record's id, key or name -> a link; a dry run unless told to write
  records.py     what the mover reads and writes: the brain's records, whole, and a batch with its receipt
  __main__.py    python3 -m pkg.schema checks | ceilings | to-link
```
