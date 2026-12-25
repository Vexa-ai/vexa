# Room page and voices: the contract (room-voices.v1)

The room page (`/room`) records a talk in one room with a phone's microphone, as voice notes. After a
note ends, the server may tell the voices in it apart. This page fixes what the page reads and sends,
so both sides code to it. Beta: nothing here promises a figure.

## 1. The switch and the confirmation

A person setting of identity, in the closed vocabulary of `GET`/`PUT /user/settings`:

| Key | Values | Meaning |
|---|---|---|
| `in_person` | `""` (off, the default) or `"in-person.v1"` | the person switched recording in a room on and confirmed text v1 below |

- Only the person changes it, with their own credential (like `presence`).
- The page offers the room recording only while it is `"in-person.v1"`. Turning it off is `""`.
- The voices job reads it with `GET /internal/users/{id}/settings` when a note ends, and tells voices
  apart only when it is `"in-person.v1"` then.
- Text v1, shown word for word before the switch turns on:
  > I will tell everyone in the room, before I start, that Vexa writes down what is said and tells
  > the voices apart for this recording only, and I will record only when they have agreed. I will
  > not use it for people in Illinois, Texas or Colorado.

A new text is a new value (`in-person.v2`); an old value then counts as off.

## 2. Voices on the lines of a note

For a `voice_note` meeting whose owner had the switch on when it ended. Nothing changes while the
note is live; text never waits for voices.

`meeting.data.voices` (read with the meeting):

```json
{ "state": "working" | "done" | "failed" | "withdrawn", "names": { "1": "Anna" } }
```

Absent: voices were not asked for (switch off, or an older note). `names` holds only names a person
gave; a voice with no name is shown as «Voice N».

Each segment of the transcript, once `state` is `done`:

| Field | Value |
|---|---|
| `speaker_key` | `"voice:1"`, `"voice:2"`, … numbered by first appearance in this note; `"voice:both"` for a line where two talk at once; `null` when not told |
| `speaker` | the given name, else `"Voice N"`; `"Two at once"` for `voice:both` |
| `speaker_from` | `"voice"`, or `"person"` when a person named it |

A line cut where the voice changes is withdrawn and sent again as two lines with new `segment_id`s;
the words of a settled line never change, only its label.

## 3. Rename

`PUT /meetings/voice_note/{native_id}/voices/{n}?meeting_id={id}` with `{"name": "Anna"}`, 1 to 64
characters after trimming, or `{"name": null}` to go back to «Voice N».

- Only someone who may edit that transcript. `404` for anyone else, as for the meeting itself.
- `200` with the new `meeting.data.voices`; the segments of that voice carry the name at once.
- `409` while `state` is not `done`.
- The name stays on this meeting's lines only. It is never put on any voice data.

## 4. «No»: withdraw the labels

`DELETE /meetings/voice_note/{native_id}/voices?meeting_id={id}` → `200`, `state: "withdrawn"`.
Every `speaker_key` of the note goes back to `null`, `speaker` to the note's own speaker name, and
the names are dropped. The note is never told apart again. It is taken at any time, also while the
note is live or before voices were asked for: then `voices` becomes `{"state": "withdrawn"}` and the
job never runs for it. The page sends it for every part of a recording when someone in the room
says no, during the recording or after.

## 5. What is never kept

- The numbers that describe a voice live in the memory of one job and die with it: never on disk,
  in a log, a queue, a backup or a crash report, never compared between two meetings.
- No face, no voice print, no matching a person in another meeting.
- Sound of a note is kept only as the account's own recording setting says, and never past the end
  of the day it was recorded (UTC). Voices are told apart only while it is there.

## 6. The stand-in

Until the server side stands, `meetings/clients/dashboard/scripts/room-voices-stand-in.mjs` answers
sections 2 to 4 for the page's own test, with invented lines only.
