# Room page and voices: the contract (room-voices.v1)

The room page (`/room`) records a talk in one room with a phone's microphone, as voice notes. After a
note ends, the server may tell the voices in it apart. This page fixes what the page reads and sends,
so both sides code to it. Beta: nothing here promises a figure.

## 1. The switch and the confirmation

A person setting of identity, in the closed vocabulary of `GET`/`PUT /user/settings`:

| Key | Values | Meaning |
|---|---|---|
| `in_person` | `""` (off, the default), `"in-person.v2"` or `"in-person.v1"` | the person switched recording in a room on and confirmed text v2 (words only, what the page asks now) or v1 (words and voices) |

- Only the person changes it, with their own credential (like `presence`). A service may only switch it off.
- The page offers the room recording only while it is `"in-person.v2"`, the text it shows now; a person who
  confirmed v1 is shown as off until they confirm v2. Turning it off is `""`.
- The voices side reads it with `GET /internal/users/{id}/settings` and tells voices apart only while it
  is `"in-person.v1"`.
- Text v1, shown word for word before the switch turns on:
  > I will tell everyone in the room, before I start, that Vexa writes down what is said and tells
  > the voices apart for this recording only, and I will record only when they have agreed. I will
  > not use it for people in Illinois, Texas or Colorado.

A new text is a new value (`in-person.v2`); an old value then counts as off.

The page itself shows only where the operator names `room_recording` in the dashboard's `VEXA_FEATURES`. It
shows nothing of voices, names or renaming unless the dashboard's `/api/config` says `roomVoices`, which it does
not today: a voice note keeps no sound for the separator to read, so the page asks for and promises only words.

## 2. Telling the voices of a note apart

For a `voice_note` meeting from one microphone. Nothing changes while the note is live; text never
waits for voices. The server does it by itself when a note ends, where the operator switched it on; the page also asks
once, after the end, and waits for the answer (a note the server already labelled is labelled again):

`POST /meetings/voice_note/{native_id}/voices?meeting_id={id}` →
`200 {"meeting_id", "voices": <count>, "lines_labelled", "two_at_once", "beta": true}`.

Refusals carry `detail: {"reason", "message"}`:

| Status | `reason` | The page |
|---|---|---|
| `403` | (feature off) | shows nothing about voices |
| `404` | `not_found` | shows nothing about voices |
| `409` | `switch_off`, `voices_off`, `no_segments`, `not_one_microphone` | shows nothing about voices |
| `409` | `off_when_recorded` | says the part was recorded while recording a room was off |
| `409` | `withdrawn` | says someone said no |
| `409` | `not_kept` | says the sound of this part is not kept |
| `409`/`429` | `not_completed`, `already_running`, `changed`, `busy` | asks again a few seconds later, ten times; then says Vexa is still at it |
| `502` | `voices_failed` | says the voices could not be told apart this time; the lines are unchanged |

Once labelled, each line's `speaker` is `"Voice N"` (numbered in this note only), `"Voice 1 and Voice 2"`
for a line where two talk at once, or the name a person gave that voice. The words of a line never
change, only its label. The voices record itself is not part of the meeting's answer.

## 3. Rename

`PUT /meetings/voice_note/{native_id}/voices/{n}?meeting_id={id}` with `{"name": "Anna"}`, 1 to 64
characters on one line after trimming, or `{"name": null}` to go back to «Voice N».

- Owner only: `404` for anyone else, as for the meeting itself.
- `200 {"voices": ...}`; the lines of that voice carry the name at once.
- `409 not_done` while the voices are not told apart; `422 bad_name`; `422` with a plain `detail` when `name` is
  neither a string nor null.
- The name stays on this meeting's lines only. It is never put on any voice data.

## 4. «No»: withdraw the labels

`DELETE /meetings/voice_note/{native_id}/voices?meeting_id={id}` → `200 {"voices", "lines_restored"}`.
Every line's speaker goes back to what it was, the names are dropped, and the note is never told
apart again. It is taken at any time, also where the feature is off, while the note is live, or
before voices were asked for. The page sends it for every part of a recording when someone in the
room says no, during the recording or after.

Switched on in two places: the operator names `room_voices` in meeting-api's `VEXA_FEATURES` (`all` does not
include it) and names the voices service in `VOICES_SERVICE_URL`, a transcription service started with
`VOICES_MODEL_DIR`; the person sets `in_person`. Only notes started while `in_person` was on are told apart.

## 5. What is never kept

- The numbers that describe a voice live in the memory of one run and die with it: never on disk,
  in a log, a queue, a backup or a crash report, never compared between two meetings. Only times
  and voice numbers leave the separator.
- No face, no voice print, no matching a person in another meeting.
- Voices are told apart from the note's kept recording, and only on the day of the recording (UTC).
  A voice note starts with recording off today, so it keeps no sound, and the voices side answers
  `409 not_kept`; the page then says that the sound of this part is not kept, and shows no voices.
  Whether a room recording keeps its sound for that day, and under which setting, is the voices
  side's to decide and to state: this page does not change it.

## 6. The stand-in

Until the server side stands in a test stack, `meetings/clients/dashboard/scripts/room-voices-stand-in.mjs`
answers sections 2 to 4 for the page's own test. It does not listen to voices: it numbers the lines
in turn, which is enough to show the labels, the renaming and the «no».
