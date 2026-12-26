# transcripts

What was said in a meeting: taken from the bot's stream, stored, and read back.

| File | What it holds |
|---|---|
| `app.py` | the routes over the transcript store as one router, in the order they are matched; `create_app` serves them alone |
| `router.py`, `read.py` | the transcript routes; the steps they share |
| `ingest.py`, `stream_worker.py`, `db_writer.py` | an entry of the stream to the live rows; the loop that reads the stream; the live rows to Postgres |
| `segment_entry.py` | the signer of a stream entry, a copy of the contract's (`signed_entry` at the door) |
| `ports.py` | `TranscriptStore`, `RedisBus`, `PubSub` |
| `sql.py` | the store over the tables, with `sql_segments.py`, `sql_search.py`, `sql_import.py`, `sql_speaker.py`, `sql_silencing.py`, `sql_refusals.py`; a meeting's own parts are in `meeting/record` and `meeting/sharing` |
| `one_speaker.py` | which rows are one person's, when they may be taken out, and what else on the row names them; both stores decide by it |
| `refusals.py` | who asked in the chat to be left out, kept until what they said before is erased; both stores decide by it |
| `redis_bus.py` | the Redis side |
| `fakes.py` | `InMemoryTranscriptStore` and `FakeRedisBus` |
| `import_.py`, `gaps.py`, `cursor.py`, `open_drafts.py`, `segment_time.py` | a transcript brought in; what is missing; `?since=`; drafts left open; times of a segment |
| `obs.py` | the log lines and trace id of this part |
| `gap_fill.py`, `transcription_run.py` | the records on `meeting.data` that filling missing sound and transcribing on request work from |
| `pipeline_settings.py` | how long words wait in Redis before they are stored, and when one replica takes over from another |
| `models.py` | the service's one SQLAlchemy mirror (`meeting/tables/models.py`), named here for the store that reads it |

## The stream
Only an entry signed with a token of the meeting it writes for is taken (transcript.v1 `StreamEntry`); any other is
acknowledged and dropped. When the entry is good and the failure is ours (no signing secret, a store that does not
answer), it stays unacknowledged and is tried again about once a minute, for at most an hour or 60 deliveries, then
dropped with the log line `segment_entry_given_up`. A retried entry never replaces words stored or withdrawn after it.
