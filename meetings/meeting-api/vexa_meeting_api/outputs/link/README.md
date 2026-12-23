# link

One long read of everything about a person's calls: `GET /link/events` blocks until a call of
theirs changes state or a new line is said in one that is running, answers, and is asked again
with the cursor it returned.

## Files

| File | Why it exists |
|---|---|
| `__init__.py` | the door: `build_router` |
| `router.py` | `GET /link/events`: parameters, the 429 answer, nothing else |
| `wait_for_signal.py` | one call that waits until a line of a meeting is worth an agent's turn |
| `events.py` | what one read answers, as its ordered steps |
| `cursor.py` | what the caller hands back between reads, and how it stays under the query cap |
| `open_reads.py` | at most two open reads per person, counted across replicas |

The folder has no storage of its own: it reads through the transcript store's `listen_calls` and
`get_transcript_by_id`, and writes one stamp through `annotate_meeting`. Their stand-in is
`InMemoryTranscriptStore` of `transcripts/fakes.py`.
