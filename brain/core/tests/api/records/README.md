# tests/api/records: the doors of records

One file a promise; each acts as core_app with a person as the caller, on a base of its own (lib.fresh_db).

- `unseen_is_missing.py`: a record you may not see is missing; many reads equal reads one by one.
- `own_id.py`: only you create your own id.
- `change_needs_right.py`: an edit, an end and its undo need the right to change.
- `earlier_text.py`: an edit keeps the earlier text once, whole.
- `stream_by_position.py`: the stream gives every fact you may see once, in order, within its window.
- `search_sees_only_yours.py`: a search finds by word, only what you may see.
- `erase_stop.py`: only a person stops themselves for an erase.
- `joining_gives_no_rights.py`: joining gives no rights over the person.
- `read_marks_used_day.py`: opening a record marks its used day; the Brain's own work does not.

With no database (run by `../run.py`):

- `test_create_in_offline.py`: a create with a field it does not read is refused before any statement.
- `test_doors_press.py`: a press is verified as signed, in both forms.
- `test_reads.py`: a cursor cannot be forged or used for another read.
