# contrib · the fixture of pkg/contributions.py (Columns, PagePart)

Two packages, never installed into a brain, read only by `brain/installer/pkg/tests/contributions_test.py` (kept apart from
`tests/packages`, so no other test compiles them):

- `2_shelf` (Shelf), the target: a Book Type with its Entry (one joined column of its own) and its View (two sections). It names
  no other package.
- `3_extra` (Extra), the contributor: uses Shelf, imports its Entry and Type, and adds joined columns to the Books list
  (Columns) and a section to a Book's page (PagePart).

Both use the Shell, which must declare the Contribution Type (the test adds it to the Shell's package.py when the Shell does
not declare it yet).
