# words

One file for each word a package may say. It reads the word and makes the records it stands for.

## Why it exists

A package says `class SetNextStep(Tool)`; the core stores a record of kind Tool. Between them stands one file, `tool.py` with
`tool_record.py`. To learn what a word means, start at its file.

```python
class SetNextStep(Tool):
    """Set the open deal's next step."""
    on = Deal
    next_step = Field(max=500, required=True)
    steps = [do.edit(on=it, set={"next_step": arg.next_step})]
```

becomes a record at the key `tool:starter/set_next_step`.

The Shell's Package line may say `joined={"ui/shell.js": ["ui/a.js", "ui/b.js"]}`: at install each such file is made from its sources in that order, each after a comment line with its name, and only the joined file is served.

## The tree

```
words/
  readers.py       every word and what reads it; a word that is not here is refused by name

  type.py          a Type: fields, access, title, key         fields.py    Field, List, Ref, Shape
  link.py          LinkKind                                   flow.py      Flow: stages and moves
  group.py         Group, Collection, Audience, Act           record.py    Seeded, Declaration
  tool.py          a Tool as written                          tool_record.py   the record it becomes
  automation.py    Automation                                 mapping.py   Mapping
  connection.py    Connection                                 grant.py     Grant: who holds what on a record
  view.py          a View as written                          page.py      the page it becomes
  screen.py        Entry, Words, Component                    colors.py    Colors
  extension.py     Columns, PagePart: added to another package's pages

  contract.py      a value against a contract's schema        catalog.py   what a page may be made of
  written_by.py    a kind that names its only writers         creates.py   what is created is whole
  answer.py        a Type whose records a press answers
  part.py          one record of a release                    names.py     keys and names
```

A new word needs: its class in `sdk.py`; its file here, with a line in `readers.py`; a place for what was read in `PackageSpec`
(`../read/package.py`), and its section in `../read/modules.py` for packages split over folders; and its records, added in
`compile_package` (`../release/release.py`).
