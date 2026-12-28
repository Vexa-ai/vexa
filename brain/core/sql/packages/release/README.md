# release

A package release: read, fit, checked, written, answered, its rights, its waits and its ends.

- `release.sql` The answer of core_apply (packages/release/release.sql), made from the plans: who gains or loses access, and what changes, key by key.
- `checks.sql` What stands in the way of a release: every reason, not only the first. Each check answers rows of (what, name, why):
- `ends.sql` What a release ends: what the last release had and this one has not, and what becomes of the records of others, one stage at a time.
- `fit.sql` Whether the records people have fit the kinds a release describes: the `fit` of core_apply's answer (packages/release/release.sql).
- `one.sql` One release: all it would do, read before anything is written (core_release_plan), and the writing of it (core_release_do).
- `read.sql` A request to put releases in force, read once: each record with its id, its text as it will be written and its links, every name in them
- `release.sql` Putting releases in force in one call: every record of every package named, in one transaction, or nothing.
- `rights.sql` The change rights a release gives on its package's records, written down as it gives them: one row for each place, package, record,
- `release.sql` What a release waits for when packages name each other, for packages/release/release.sql.
- `write.sql` How a release's records are written: what becomes of each record written beside a setup, and the records as they will be
