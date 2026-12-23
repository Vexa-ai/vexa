# meeting_tables

The tables a meeting lives in: `meetings`, `transcriptions` and `meeting_sessions`, with their indexes.
The Meeting API owns these tables; Identity reads the declaration only because its schema sync still
creates them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `models.py` | the three tables, their columns and indexes, and the one `Base` they hang on |
| `index_texts.py` | the text an index and the query it serves must share character for character, and the two status sets inside it |

What a row means, and which status may follow which, is the Meeting API's. Nothing here reads or writes a row.
