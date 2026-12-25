# refusal

One gate between a meeting's captured sound and everything that copies, sends or stores it.

| File | Why it exists |
|---|---|
| `gate.ts` | The gate: a frame is offered once, and everyone who wants sound reads what passed. |
| `after-refusal.ts` | What else ends when the gate closes: speech not yet transcribed, and the recording. |

Sound enters at three places: `capture/frame-intake.ts` for a meeting page, `wiring/meeting-backend.ts` for a
meeting without one, and `wiring/call.ts` for a call. A further place that takes sound must offer it here too.

**What it does.** It passes everything until somebody in the meeting writes a stop word (`chat_stop_words`). Then it
closes for the rest of the meeting, before the bot leaves:

- no frame reaches the transcription lane or the captured-signal tape;
- speech the lane still holds, or that waits for its turn or a retry, is not sent (`after-refusal.ts` for the lane, and
  the speech client's `maySend` right before each request); an answer still on its way is thrown away, untaped;
- the recording keeps the chunks it had; the one being recorded is dropped whole. A screen recording is ended the same
  way: the part under way and every part not sent yet are thrown away;
- names, captions and speaking times are no longer noted;
- the stop line itself, and any line after it, is not published.

**When the meeting has to be told first** (`chat_notice_first`) the gate starts `waiting`. The capture is attached, so
that a stop word is read before anything is kept, but its sound and captions, when somebody spoke, and the chat are
dropped, and no recording starts. The gate opens when the notice was seen in the meeting's chat. If it was not, or if the chat reader did not
start, the gate closes and the bot leaves. Who is in the meeting may be noted while it waits.

What was already sent before the stop word stays. The meeting's owner can delete it with the meeting.

**In a call** each participant decides for themselves, on the page they join from, and the others go on (`leaveOut`,
`letBackIn`). That takes a source whose every frame carries the key of the person it is of. `adapters/livekit-room.ts`
ends its subscription to their sound; the gate stops what is on its way; the lane forgets their channels (`forget`): the
sound it holds, the text not confirmed yet and the answers it waits for, with the drafts already shown withdrawn. A
request of theirs that waits for its turn or a retry is not sent (`wanted`). No log names them from then on.

**What it does not do.** In a meeting with a page it leaves nobody out while others go on: one refusal ends the
capture for all. The bot reads the chat a moment after a line is written.
A voice note has capture of its own and does not pass through it.

**What a consumer owes.** Read frames only from `onPass` and never change their samples. On `onRefusal`, drop at once
whatever is still in memory for those `isOut` names; do not send it to finish a sentence.
