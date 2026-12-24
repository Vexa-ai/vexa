# silence

One person's voice taken out of a meeting's recording, by the times of the transcript. Asked for with the erase of
their words (`meeting/record/erase_speaker.py`), done by the `recording-silence` loop.

| File | What it holds |
|---|---|
| `plan.py` | which stretches are silenced and which are kept, and when the times cannot be trusted. Pure |
| `record.py` | the states of one silencing on the meeting's row, `data.recording_silencing`. Pure |
| `cut.py` | the sound: decoded, zeroed, encoded and checked with ffmpeg |
| `job.py` | the steps and their order: a new file, read back, put in place, then the earlier files deleted |

The rows are kept by the transcript store (`transcripts/sql_silencing.py`), which decides by `record.py` under the row
lock. The person's times are taken in the same request that erases the words, because the erase removes them; they are
stored without a name, no answer carries them, and they go as soon as the recording is cut or cannot be.

What is kept is what a line gives to somebody else by name, at least `MARGIN_MS` away from every time of the person.
All other sound is silenced. A recording whose times cannot be trusted is refused, not guessed at.

Tests: `tests/`.
