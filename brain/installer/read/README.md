# read

What the folder of a **Package** says, read as text.

- **Concern:** what the folder of a **Package** says.
- **Without it:** one would have to run the files of a stranger to know what is in them.
- **With the others:** it goes by the list in [words](../words/README.md). Everything after it in the installer goes on with what it gives.
- **Tried alone:** [its test](../tests/test_read.py) gives it small folders. Nothing has to stand in.

## The folder of Notes

```
notes/
  package.py            package = Package("Notes", "1.0.0"), and `from .models import memo`: which files it is made of
  models/memo.py        class Memo(Kind): line = Field(max=80)
  pages/memo.html       how a Memo looks
  setup/first.md        a text that one of the files names
  README.md, tests/     no part of it
```

```
1  which files are part of it?            all but README.md, tests and what is hidden     folder.py
2  what is it called, what does it use?   Notes, 1.0.0, nothing                           lines.py
3  what does each file say?               Memo is a Kind, and has a `line` of 80 letters  classes.py, values.py
4  is something in it that nobody should get?   an address of a person, a key: refused    clean.py
```

Somebody writes `import os` or `open("…")` into `memo.py`. It would do nothing, for nobody runs that file. But it is no word of a **Package**, so it is refused, with the file and the line.

## The files

- [package.py](package.py): **the whole Package** from its files, and what each name in them means. Begin here.
- [classes.py](classes.py): **a word written as a class**, `class Memo(Kind):`, with its lines.
- [values.py](values.py): **what may stand to the right of «=»**. All that is not named there is refused, so whatever Python learns to write, a **Package** cannot.
- [lines.py](lines.py): the lines that are no class: the name of the **Package**, what is imported, a value with a name in capitals.
- [steps.py](steps.py): **Steps that several Tools share**, written out where they are used. So whoever reads on never meets `do.use`.
- [folder.py](folder.py): which files are part of it. A link that leads out of the folder is refused.
- [clean.py](clean.py): **what must never be in one**: the address of a person, a key, a token. What was found is never repeated, only where it stands.
- [source.py](source.py): **a version**: what makes two the same, the sum of the files and of the installer that read them, and which number comes after which.

## What always holds

- A file is parsed and never imported or run.
- What stands in a page, in a comment and in a text that is named is looked through for keys and addresses too. An address at `example.org` is nobody's and may stay.

## Doors

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `read` in package.py | `folder: str \| dict[str, str], used: dict[str, Package] = {}` | `Package` | `Refused`: `miswritten` with the file and the line; `missing`; `unsafe` |
| `head_of` in package.py | `files: dict[str, bytes]` | `{name, version, uses, rules}`. Nothing else is read, so it can be asked before those it stands on are there | `miswritten`, `missing` |
| `files_of` in folder.py | `folder: str` | `{path: bytes}` | `missing` without a package.py; `unsafe` for a link that leads out |
| `source_of` in source.py | `folder: str` | `{files_sha256, installer}`, two sums | as `files_of` |
| `next_version`, `numbers` in source.py | `version: str` | `"1.4.2"` gives `"1.4.3"`; `(1, 4, 2)` | `miswritten` when it is no numbers with dots |
| `lies_in` in source.py | `version, said: str` | `bool`: is it what `uses` asks for, such as `^1.2` | as `numbers` |
| `found` in clean.py | `texts: dict[str, str]` | `list[str]`: where an address, a key or a token stands | never |

`folder` is a folder, or the files of a version that a **Brain** keeps, `{path: text}`. `used` holds the **Packages** it stands on, read before it.

What a `Package` holds stands at its class in package.py, and what a `Word` holds, one class of a **Package**, at its class in classes.py. A mistake in a word is said by its `refuse(why)`.

A value is plain data, or a `Name`, `Path`, `Call` or `Filled` of values.py. `joined(parts: list)` puts a text together, at once when all of it is known.
