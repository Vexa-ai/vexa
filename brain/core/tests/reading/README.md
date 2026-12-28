# reading

Finding, sorting, counting and following changes: the answer is right and complete, and holds only what the caller may see.
The rules are in [`core/sql/reading`](../../sql/reading/README.md). Each test acts as the application does: core_app, a person as the caller.

- `sees_only_its_own.py`: a find answers only what the caller may see now, and a right that goes closes at once
- `pages_whole.py`: paged and sorted finds give every record of their set once, in their order
- `ended_left_out.py`: an ended record is left out unless the ended ones are asked for
- `search_words.py`: search finds exactly the records holding every word; no words, no answer; at most 500
- `conditions.py`: a condition gets the same answer from the database and from the API
- `many_records.py`: many records in one read get what each gets alone, and only the links the walls show
- `counts.py`: tally counts what find answers; sum counts only what the ledger wrote
- `stream_window.py`: the stream gives each fact once, by position, at most lim a window; its term is two days
- `prepared_tables.py`: the prepared tables equal the truth, a planted row gives nothing away, a rebuild brings 0

How they ask (a record made, a find read to its last page, a wait for a state) is at the end of `../lib.py`.
