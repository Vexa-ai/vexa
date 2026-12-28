# install

From the names a person typed to the list of changes the brain is asked for.

## Why it exists

Someone types `starter base shell`. Base has to come first, and the brain should know which lines the records came from. That, and
what can only be judged beside the version in force, is what this folder adds; the rest is the brain's to say.

`install` sends the folder's own release. `back` makes the files of an earlier release again, under a version above the one in force.
`end` sends the version in force and no records.

A new version is checked both ways: each package it uses is in force inside the range it asks for, and each package in force that
uses it still finds it inside its own range. The second is refused unless that package comes along in the same request; on `back`,
which is never held, and for a package the operator names in `--outside-range`, it is only said. A package in force whose release
cannot be read is refused the same way, by name. Only the installer holds this second check: the brain does not refuse such a release
itself, so another client, or a package installed between a look and its write, is not held by it.

With `--at <group>` a package comes into force in that group and in every group inside it, beside what holds for everyone. What is in
force there, the versions it has had and the packages that use it are read of that group alone; a package it uses is the nearest one, of
the group, then of a group above it, then everyone's. A group does not have to come along with everyone's packages, so none of those is
asked whether it still fits. `end` takes away the group's own, and what holds from above is back. A package that several groups need is
installed in each, or in one above them.

## The tree

```
install/
  install.py     the changes for install, back and end; a package after those it uses
  versions.py    versions and ranges, and the one line of package.py that says them
  boundary.py    whether this installer is the reviewed one: only packages may differ from the base; an edited installer writes nothing
  source.py      the commit, what differed from it, and which installer made the release
  in_force.py        what the brain keeps of a package: the version in force, the files of a release, and what a released type may not drop
  checks.py      a release beside what is in force: the limits of an automation, and what several packages add to one page
  declared.py    every name a release refers to is declared by somebody; unowned.json lists the known exceptions
  beside.py      what several packages add to one list or one page: how many, and each once
```

## Also in this folder

- `broker_list.py` The broker's list: the sums of the automations and mappings whose calls the broker runs, as connection_pins.v1.json holds them.
- `released_copy.py` pkg.install.released_copy · the installer's own tree, named file by file, for a copy that carries no git history.
