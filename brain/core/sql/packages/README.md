# packages

What a package adds to a brain, and how a new release of it is put in force.

## How it works

A package brings records, not code: the kinds it knows, its pages, tools and automations. They are listed in one record, its setup.
A setup that lands on a group is in force for the group's members, those of the groups inside it included; one that lands on "all" is in
force for everyone. Both go in by the same call and the same release: it only names the place (`places.sql`).
Its automations run where it is in force: for everyone, or on that group's records alone (`../work/worker.sql`). In a
collection marked `each` those are the group's own: what a group inside it files goes to the box of that group.

```
a release ──> what would change ──> what stands in the way ──> the changes are written ──> the setup lands ──> kinds and declarations are in force
```

`core_apply` does all of it in one call and one transaction. One call is enough to install: it names the kinds of change that may happen, and goes in
only if no other would. Whoever wants to see first asks for a look, which writes everything, takes it back and answers what it did, with a digest; a
later call that names that digest goes in only if the same would still happen. A release with anything in its way writes nothing, and the
answer says everything that is in the way. The API can also write what `core_apply_diff` works out itself, record by record.

A record belongs to the package whose setup it is filed in or whose setup lists its key. A record in the names of a group that one package alone lists goes
with that group, filed or not, as long as the operator wrote every revision of it.

## The tree

```
packages/
  README.md          this page
  kinds.sql          what must a record of this kind look like
  kinds-landing.sql  how a setup's kinds come into force where it lands
  places.sql         where is it in force, and what does each place keep for itself
  declarations.sql   what may a package ask of the core
  declarations.sql        who made a record, at which key, and who wrote on it since
  apply-owners.sql   whose is each record, and may a package take in one written before installs
  apply-steps.sql    the steps of the diff: who asks, the ids, the lists, whose each record is, what is retired and written
  apply-facts.sql    the facts beside the diff: what retired records carry, what a landing alters, what access it adds
  apply.sql          what would this release change: the steps, in order
  whose-access.sql   whose access would that move
  tools.sql          which tools is the caller offered
  release/read.sql   which record does each name in a release stand for
  setup-names.sql    what every Setup lists, kept by name
  release/checks.sql what stands in the way of this release
  release/fit.sql    do the records people have fit the kinds a release describes
  release/release.sql  what a release waits for when packages name each other
  release/write.sql  how a release's records are written
  release/ends.sql   what a release ends, its own and others' records
  release/release.sql what a release answers: access and changes
  release/one.sql    one release: what it would do, and doing it
  release/release.sql        put these releases in force, in one call
```

## What always holds

- The core knows no package by name.
- The core counts no levels of places and has no name for one. What people write at a place is read there and nowhere else, until somebody shares it.
- A release names a record by key and never by an id it guessed.
- A package never gives a right the laws refuse. What it reopens for its own kind was approved by name.
