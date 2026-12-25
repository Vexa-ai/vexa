# transcribe: deferred transcription from the recording

Serves the sealed `POST /meetings/{meeting_id}/transcribe`: a completed meeting with a master
recording gains transcript rows on demand. Composes the recordings seam (finalize-on-read →
master bytes) and the transcript store's `upsert_segments`; the STT hop is the
service's one speech client, `stt_client`, on the deferred tier; a busy backend (503) is waited for within
the caller's own request. The language is stored as a code of the sealed transcription-language catalog, and
a segment that cannot be placed in time is left out; every refusal is a typed `TranscribeFault` the
router maps to an HTTP status: never a silent `[]`.

Off unless `VEXA_FEATURES` switches on `recording_transcribe`. The audio goes only to a backend this
deployment operates, with the credential the caller's bots would use; a caller whose bots use their own
endpoint is refused (`own_backend`), and so is every caller where a service authority admits bots.

With `recording_retranscribe` on as well, `{"replace": true}` transcribes a meeting that already has a
transcript. A run then takes the meeting in the database (`meeting.data.transcription_run`), so it is the
only one across every process; its hold expires, so a restart does not block the next. It covers all of
the meeting's recordings, and its result replaces the speech rows in one transaction. The new rows take
their speakers from the old by overlap in time (`speakers.py`). The old rows are first written to object
storage and read back (`previous.py`); `{"restore": true}` swaps them in again, and erasing the meeting
erases them. A failed or empty
result leaves the old rows. A meeting takes five runs in 24 hours, whatever their outcome.

Sound that was captured and never transcribed live is filled in without being asked, where
`TRANSCRIPT_GAP_WORDS_INTERVAL_S` is above 0 (`gap_words.py`, `gap_ranges.py`). It takes only the stretches the bot
reported as missing, adds rows with the source `recording`, changes no other row and is charged to nobody.

Once one person's words were taken out of a meeting its recording is not transcribed (`speaker_erased`): the voice is still
in it, and the row does not say whose. The kept old rows lose the same person (`PreviousTranscripts.remove_speaker`), so
`restore` stays open. While somebody who asked in the chat to be left out still has words in it, no run starts and none
writes (`speaker_refused`). Neither meeting gets missing sound filled in: those rows would carry no name.

## Voices of a voice note (beta)

`voices.py` and `voices_router.py`: after a voice note ends, its lines are labelled «Voice 1», «Voice 2» from the
separator the deployment names in `VOICES_SERVICE_URL` (`/v1/audio/voices`, times and voice numbers only), where it
names `room_voices` in `VEXA_FEATURES`, the owner's identity setting `in_person` is `in-person.v1`, and was so when the
note started (the start keeps it on the note, `data.voice_note.in_person`). Only the speaker of
a line changes, through `replace_transcript`; the record is `outputs/transcripts/voices_record.py` (`data.voices`
for readers, `data.voices_lines` kept inside). `DELETE .../voices` puts the speakers back at once, and a labelling
run that finishes after it writes nothing: the writer refuses voices onto a row where someone said no. Any failure of a
run leaves `failed`, or `done` where an earlier run's labels stand. Routes: `/meetings/voice_note/{native_meeting_id}/voices[/{n}]?meeting_id=`. Tests:
`tests/test_voices.py`, and `tests/postgres/test_room_voices.py` over Postgres.

## Front door
- `build_router(store, stt_for, resolve_master, every_master, versions)`: the mountable route (the unified app mounts it).
- `transcribe_meeting(...)`: the flow core (callable directly in tests): owner-only,
  only after the meeting ended, a second run refused, the meeting held across every process.
- `TranscribeFault`: the typed refusal (`kind` + optional provider status/code).
- `normalize_language`: provider language value → catalog code (or None).
- `adapters.HttpSttTranscriber`: a recording decoded by ffmpeg and sent over `stt_client` in windows of 30 s, as an
  upload is, the answers joined in the recording's own time; `transcriber_for(url, token, model, owned)` makes one
  from the caller's bot settings.
- `adapters.master_audio_resolver(repo, storage)`: recordings seam → `MasterResolver` port.
- `adapters.every_master_resolver(repo, storage)`: every recording in order → `EveryMaster` port.
- `fakes.FakeSttTranscriber`: offline driver for tests.

## Tests
`tests/test_deferred.py`: real backends' answers and what must come of each.
`tests/test_retranscribe.py`: runs that replace a transcript, `tests/test_speakers.py`: who a
new row is named after, and the service's `tests/postgres/test_retranscribe.py` the same store methods over
Postgres (opt-in).
