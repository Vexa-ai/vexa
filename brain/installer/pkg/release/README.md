# release

One package becomes one release: every record it will write, worked out from its folder alone.

## Why it exists

What was read in review must be what is installed. So `python3 -m pkg build` makes a release from the folder, the packages
it uses and the core of the same tree: no brain is asked and no clock is read, and the same tree gives the same bytes on every machine.

An install compiles a package several times. The reading of it is kept in the process while its bytes, and those of the packages it
took something from, are the same; a compile changes nothing of what was read.

## The tree

```
release/
  release.py     compile_package: word by word, in a fixed order
  packages.py    the packages in reach, this one and those it uses, and the kept readings
  records.py     the records, as `release_record` of brain-api.v1 takes them
  ids.py         a record's id from its key, for the outside list, the stand-in brain and the names in an answer
  release.py      every grant of the release, in one list; who is a member of which group is not in it
  later.py       the rights a tool moves each time it is used, and a type with every record of it
  refs.py        what it declares, and what it names
  files.py       the files it serves: the page, styles, icons
  records.py       refuses an email address that may be a real person's: everyone signed in may read a release
```

## Also in this folder

- `outside_list.py` pkg.release.outside_list · the hashes in the broker's pin file, taken from the packages.
