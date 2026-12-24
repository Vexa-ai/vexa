# meeting_tables

The tables a meeting lives in: `meetings`, `transcriptions` and `meeting_sessions`, with their indexes. And the
two that say how long it is kept: `legal_holds` and `retention_policies`.
The Meeting API owns these tables; Identity reads the declaration only because its schema sync still
creates them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `models.py` | the tables, their columns and indexes, and the one `Base` they hang on |
| `index_texts.py` | the text an index and the query it serves must share character for character, and the two status sets inside it |
| `legal_hold.py` | whether a legal hold covers a meeting, as Postgres functions both services ask, and the trigger on `meetings` |

What a row means, and which status may follow which, is the Meeting API's. Nothing here reads or writes a row.
