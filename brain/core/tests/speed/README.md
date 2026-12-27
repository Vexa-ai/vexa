# speed

It stays fast when it is large. These pass or fail:

- `consent_erase.py`: joining a group by consent, and finding the webhooks an erase switches off, read no more when a person's history is ten times as long
- `dense_kind.py`: the newest facts of a kind with 20,000 of them are a short read
- `find_keys.py`: the keys of a search with no collection named cost what the caller holds, not how many collections the brain has
- `install_edits.py`: the look at a release reads the same pages after 200 or 2,000 edits of its records, and beside 5 or 50 other packages
- `hands.py`: whether another hand than the maker's edited a record reads the same pages at 200 edits and at 2,000
- `group_key.py`: making a record in a group's names does not check again all its maker ever wrote
- `edits.py`: an earlier text of a record, and the confirm of an edit, cost the same after 2,000 edits as after 200
- `leaf_ties.py`: joins and filings of records with nothing under them run beside each other and keep closure exact, the three traps and random writers included
- `waits.py`: two open writes side by side, in opposite order, make nobody wait who does not change the same record; what waits today is listed in it
- `growth.py`: an operation reads no more when the history behind it is ten times as long; what still does is listed in it
- `names.py`: finding a record by its name, or reading its name, does not read the record's history
- `kept_answers.py`: what one write through a tool leaves in its person's history does not grow with the writes before it
- `many_versions.py`: the tools a caller is offered do not cost more with a poor plan, whatever the number of old versions of a setup
- `one_setup.py`: with the setting one_setup on, a record's keys, its edit and the look at the next release cost the same after 31 versions as after one, and a release that changes 3 records writes what 3 cost beside 300 or 3,000
- `one_setup_live.py`: a package released 31 times with one_setup off; the next two releases with it switched on (SIDE=on) keep the Setup in force and write a tenth of the WAL or less, or with it off (SIDE=off) make a Setup each as before
- `one_large_box.py`: one collection that holds nearly everything does not slow a new right
- `others_kind.py`: a person's list of a kind costs the same however many records of that kind other people have
- `people.py`: the reads of the start page at 10,000 people
- `reload.py`: after one install the worker reads again only what it touched; with RELOAD=same, 200 changes each compared with a whole read
- `plan_budget.py`: no read goes through all records to find the few a caller sees
- `search_holders.py`: the search table stays near the size of the records it serves, however many hold each one
- `find_others.py`: a find with words reads the same pages beside 10 and 1,000 other accounts, and its milliseconds with 16 and 64 callers at once
- `find_bound.py`: the pages and milliseconds of a find with words at 500, 5,000 and 50,000 records of the caller, and a plan that never reads the whole table
- `rights_readers.py`: each reader of a right's end and of sight marks, read from the rows, costs the same pages at 20 and 2,000 of a person's, a record's or other accounts' history
- `stream.py`: an open transaction holds back only its own changes in the change stream, and its idle sequencer reads one page
- `tool_lookup_no_heads.py`: the tools a caller is offered cost about the same before the fill of the heads as after it

These measure, on a made-up brain that is the same on every version of the core. Run one on two versions and compare:

- `reads.py`: sorted lists, a list bounded by a time, and the tool offer.
- `filings.py`: writes that file new records, by the number of writers.
- `releases.py`: comparing a release with what is in force: first install, sent again, next version.
- `members.py`: many members joining a group at once, and a large group joining and leaving another.
- `bulk_links.py`: one statement that files, or lets into a group, many at once, and where its time goes.
- `used.py`: openings of records marked as their last use, the stale list of one kind, and the fill of the days of older records.
- `link_log.py`: the newest ties of a record as its other facts grow; with `weight`, what the log adds to one tie and what it weighs

## Axes

A growth test names what grows by one of these, so two tests of the same axis can be read side by side. It runs the same operation at
200 and at 2,000 of its axis, counts the pages read, and the two may differ by no more than the test's own margin.

- **a person's history**: the facts one person has written or that were written about them
- **a record's edits**: the edits of one record
- **others in the kind**: the records of other people in the same kind
- **the caller's keys**: the keys one caller holds (groups, collections, rights)
- **the holders of a record**: who holds a right to one record
- **the places**: the places in the brain
- `events_queue.py`: one more finished item of a queue, and one more outside event, at two sizes of what was done before.
