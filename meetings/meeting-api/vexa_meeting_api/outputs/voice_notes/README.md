# voice_notes

A voice note is a meeting with no platform to join (`platform: "voice_note"`). `POST /bots` makes
its row and spawns its bot; this folder is the part a meeting does not have: the socket the
person's browser streams its microphone over, and the Redis stream the bot reads that audio from.
Everything after that (the transcript, notes, search, sharing) is a meeting's.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `router.py` | the three routes, as a table |
| `recording_socket.py` | one recording stretch on the socket: ready, audio in, progress, stop |
| `audio_frame.py` | what one capture.v1 audio frame must look like to be taken |
| `audio_stream.py` | the name of a note's Redis stream, and dropping it |
| `limits.py` | the longest note, the idle timeout, the pace audio is taken at, how long the stream lives |
| `recorder.py` | the `record_voice_note` tool: ask the person's open tab to start the recorder |
| `ports.py` | `AudioStreamWriter`, `LiveVoiceNotes` |
| `redis_audio.py` | `AudioStreamWriter` over Redis |
| `fakes.py` | the audio stream in memory; the tests and the in-process app use it |
| `errors.py` | the four refusals, each with its close code and its word |

## The socket

| Frame | Meaning |
|---|---|
| server `{"type":"ready","max_duration_sec":N,"received_sec":s}` | accepted; `s` survives a reconnect |
| client binary | one capture.v1 audio frame, at most a second of mono 16 kHz Float32 PCM |
| server `{"type":"progress","received_sec":s}` | about once a second of audio |
| client `{"type":"stop"}`, server `{"type":"stopped","received_sec":s}`, close 1000 | the end marker is appended; the bot finishes the note |
| client `{"type":"ping"}`, server `{"type":"pong"}` | keeps a paused note alive |
| server `{"type":"error","error":<word>}`, then a close code | a refusal: `not_found` 4404, `bad_frame` 4400, `max_duration` 4413, `rate_limited` 4429, or `unknown_message` with no close |

Environment: `VOICE_NOTE_MAX_DURATION_SEC`, `VOICE_NOTE_IDLE_TIMEOUT_SEC`.

Frames go to `voice_note:meeting:{id}:audio` (field `f`; the end marker is field `end`, a keepalive `alive`), the
sample count to `voice_note:meeting:{id}:audio:samples`. Both expire `stream_ttl_sec()` after the last write and
`END_TTL_SEC` after the end marker, and are dropped when the note ends or its meeting is erased. The bot's own
Redis user may read that one stream and nothing else.
