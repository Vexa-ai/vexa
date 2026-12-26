# read

A package's files, taken as text. What a word means is not known here; [`words/`](../words/README.md) says it.

## Why it exists

What a package declares must be known before anything of it is trusted. So it is parsed and never imported: reading a package runs
nothing of it. `Field(max=80)` is read as a word with the value 80; `Field(max=size())` is refused, since a value must stand in the
text.

## The tree

```
read/
  folders.py      where the packages are, and which files each has
  package.py      one package.py: goes through it line by line and hands each class to the reader of its word
  line.py         the lines that are no class: Package(...), imports, record keys, named lists
  modules.py      a package split over models/, views/, tools/; and the relations its kinds declare
  templates.py    a named list of steps with places to fill, used by several tools
  values.py       a value as it stands in the text
  limits.py       what the core takes at most, read from the core's own files
```

Installing is more than reading. The installer runs nothing of a package, its tests neither. But a package's automations act in the brain, and the scripts of the package that draws the pages run in every
reader's browser. So read a stranger's package before you install it.

The readers are given to `load()` by its caller, so nothing here knows what a word means; `modules.py` knows only which words may stand in which folder.
