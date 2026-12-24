# refusal

One gate between a meeting's captured sound and everything that copies, sends or stores it.

| File | Why it exists |
|---|---|
| `gate.ts` | The gate: a frame is offered once, and everyone who wants sound reads what passed. |
| `after-refusal.ts` | What else ends when the gate closes: speech not yet transcribed, and the recording. |

Sound enters at two places: `capture/frame-intake.ts` for a meeting page, and `wiring/meeting-backend.ts` for a
meeting without one. A third place that takes sound must offer it here too.

**What it does.** It passes everything until somebody in the meeting writes a stop word (`chat_stop_words`). Then it
closes for the rest of the meeting, before the bot leaves:

- no frame reaches the transcription lane or the captured-signal tape;
- speech waiting to be transcribed is dropped, and an answer still on its way is thrown away;
- the recording keeps the chunks it had; the one being recorded is dropped whole;
- names, captions and speaking times are no longer noted;
- the stop line itself, and any line after it, is not published.

What was already sent before the stop word stays. The meeting's owner can delete it with the meeting.

**What it does not do.** It leaves nobody out while others go on: one refusal ends the capture for all. A screen
recording is stopped at once, so its last moment can hold what the bot heard while stopping. The bot reads the chat a
moment after a line is written. A call and a voice note have capture of their own and do not pass through the gate.

**What a consumer owes.** Read frames only from `onPass` and never change their samples. On `onRefusal`, drop at once
whatever is still in memory for those `isOut` names; do not send it to finish a sentence.
