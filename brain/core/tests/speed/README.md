# speed

It stays fast when it is large. These pass or fail:

- `consent_erase.py`: joining a group by consent, and finding the webhooks an erase switches off, read no more when a person's history is ten times as long
- `dense_kind.py`: the newest facts of a kind with 20,000 of them are a short read
- `find_keys.py`: the keys of a search with no collection named cost what the caller holds, not how many collections the brain has
- `group_key.py`: making a record in a group's names does not check again all its maker ever wrote
- `growth.py`: an operation reads no more when the history behind it is ten times as long; what still does is listed in it
- `many_versions.py`: the tools a caller is offered do not cost more with a poor plan, whatever the number of old versions of a setup
- `one_setup.py`: with the setting one_setup on, a record's keys, its edit and the look at the next release cost the same after 31 versions as after one, and a release that changes 3 records writes what 3 cost beside 300 or 3,000
- `one_setup_live.py`: a package released 31 times with one_setup off; the next two releases with it switched on (SIDE=on) keep the Setup in force and write a tenth of the WAL or less, or with it off (SIDE=off) make a Setup each as before
- `one_large_box.py`: one collection that holds nearly everything does not slow a new right
- `people.py`: the reads of the start page at 10,000 people
- `reload.py`: after one install the worker reads again only what it touched; with RELOAD=same, 200 changes each compared with a whole read
- `plan_budget.py`: no read goes through all records to find the few a caller sees
- `tool_lookup_no_heads.py`: the tools a caller is offered cost about the same before the fill of the heads as after it

These measure, on a made-up brain that is the same on every version of the core. Run one on two versions and compare:

- `reads.py`: sorted lists, a list bounded by a time, and the tool offer.
- `filings.py`: writes that file new records, by the number of writers.
- `releases.py`: comparing a release with what is in force: first install, sent again, next version.
- `members.py`: many members joining a group at once, and a large group joining and leaving another.
- `bulk_links.py`: one statement that files, or lets into a group, many at once, and where its time goes.
