# telemetry — the captured-signal tape

While a meeting runs, the bot can write down everything it heard and noticed, and at teardown ship those files
to meeting-api, so the same session can be replayed offline through the same pipeline.

- **The tape can never change the meeting.** Nothing here throws into capture, blocks it, or revises how the
  session ended. A fault is logged and the tape gets shorter.
- **Whole or absent.** A part is skipped rather than truncated, because half a tape reads as a complete one to
  a replay. The bot log is the one exception: a person reads it, not a replay.

| File | Why it exists |
|---|---|
| `index.ts` | The door: what other folders may import. |
| `recorder.ts` | One session of recording: the header, then frames and speaker hints in arrival order. |
| `sidecar.ts` | One stream beside the tape: captions, transport or observations. |
| `parts.ts` | The closed table of the files a session leaves. |
| `headers.ts` | The first line of each file, with the build that wrote it. |
| `cap.ts` | The size budget the tape and its sidecars share. |
| `events.ts` | The log line for the tape's own lifecycle. |
| `stt-tap.ts` | Each transcribe request and its answer. |
| `bot-log.ts` | The bot's console as a file. |
| `transcript-snapshot.ts` | The transcript a viewer was left with. |
| `upload.ts` | Teardown: which parts are sent and which are skipped. |
| `upload-transport.ts` | The streamed POST of one part. |
| `log-ring.ts` | The last console lines, kept in memory so that a failed run can send them with its last event. Not part of the tape. |

Read `parts.ts`, then `recorder.ts`, then `upload.ts`.
