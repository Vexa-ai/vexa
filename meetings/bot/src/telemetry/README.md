# telemetry — the captured-signal tape

While a meeting runs, the bot can write down everything it heard and noticed, and ship those files to meeting-api at
teardown, or the sound in parts while the meeting goes on (`VEXA_CAPTURE_SIGNAL_PART_BYTES`), so the same session can be replayed offline through the same pipeline.

- **The tape can never change the meeting.** Nothing here throws into capture, blocks it, or revises how the
  session ended. A fault is logged and the tape gets shorter.
- **Whole or absent.** A part is skipped rather than truncated, because half a tape reads as a complete one to
  a replay. The bot log is the one exception: a person reads it, not a replay. A tape that reached the size limit ends
  early, and its observations say so: `{"kind": "tape-capped"}`, with the time after which no
  sound, captions or speaker events were copied. The answers of the speech service, the transcript and the bot log are
  outside that limit and run to the end of the meeting.

- **A numbered part is whole by itself**, with a header line of its own, and `seq` runs on from one to the next. A part leaves
  the disk only when the server has it, and is sent again under the same number until then. The files beside the sound go
  along with each part as they stand; the last line of one may be cut off, and the next sending mends it. At the end the
  observations say `{"kind": "tape-parts"}`, how many parts there are and which are missing. Without that line the bot died.
- **The server keeps the parts only on the bot's last word**, given after everything else went (`keep`). Without it a no
  that could not be passed on would look like a bot that died. Each part says whether anybody in the meeting can say no;
  where nobody can, the server keeps the parts without that word.
- **None of a meeting that said no.** Nothing is sent while the refusal gate is not open. When it closes, the server is asked
  at once to delete the parts it has, until it answers; when it is not open at the end, the files are deleted and
  nothing is sent (`wiring/telemetry.ts`).

| File | Why it exists |
|---|---|
| `index.ts` | The door: what other folders may import. |
| `recorder.ts` | One session of recording: the header, then frames and speaker hints in arrival order. |
| `rolling.ts` | Cuts the sound into numbered files. |
| `part-sender.ts` | Sends those while the meeting goes on, takes them back when it says no, and says at the end that they may be kept. |
| `sidecar.ts` | One stream beside the tape: captions, transport or observations. |
| `parts.ts` | The closed table of the files a session leaves. |
| `headers.ts` | The first line of each file, with the build that wrote it. |
| `cap.ts` | The size budget the tape and its sidecars share. |
| `events.ts` | The log line for the tape's own lifecycle. |
| `stt-tap.ts` | Each transcribe request and its answer. |
| `bot-log.ts` | The bot's console as a file. |
| `transcript-snapshot.ts` | The transcript a viewer was left with. |
| `upload.ts` | Teardown: which parts are sent and which are skipped. |
| `upload-transport.ts` | The streamed POST of one part, and the last word on what was sent. |
| `log-ring.ts` | The last console lines, kept in memory so that a failed run can send them with its last event. Not part of the tape. |

Read `parts.ts`, then `recorder.ts`, then `upload.ts`.
