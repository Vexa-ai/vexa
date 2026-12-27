# @vexa/transcribe-buffer

**One idea:** audio keeps arriving, Whisper keeps being asked about the part not yet settled, and text is published as final only once Whisper has said the same thing twice.

Each speaker has one window of audio. The window is submitted again on a fixed interval; the words that stay the same from one answer to the next are confirmed and their audio is cut off the front of the window, and the rest stays as a draft the reader can already see. The module holds audio and decides; it never calls Whisper and never publishes. The caller plugs in four callbacks.

Whisper may answer long after it was asked. When a turn closes while audio is held that no answer covers, the turn is submitted once more and its text is that answer. When that answer is empty, the text of the answer before it stands, for the audio it heard, and the audio after it is handed out as without text.

```
feedAudio ──▶ speaker window ──(interval, enough audio, not silent)──▶ onSegmentReady(audio)
                    ▲                                                        │ caller asks Whisper
                    │ confirmed audio cut off the front                      ▼
onSegmentConfirmed ◀── confirm ◀──────────────────────────── handleTranscriptionResult(text, segments)
onSegmentPending   ◀── draft (the text still forming)
onAudioWithoutText ◀── audio that leaves the window with no text
```

## Files

```
src/
  index.ts                      the front door: everything a caller may import
  gmeet-compatible-buffer.ts    the buffer: speakers in, audio in, Whisper answers in, four callbacks out
  config.ts                     every setting with its default, and the values one language may override
  speaker-window.ts             one speaker's window: its audio, its state, and the cuts made to it
  submit.ts                     when a window goes to Whisper, and when it is closed instead
  confirm.ts                    what one Whisper answer means: rejected, final, a stable prefix, or a draft
  drafts.ts                     the draft on screen: replaced by its final or cleared, never left dangling
  speaker-in-log.ts             a speaker in a log line: the length of the name, never the name
  local-agreement.ts            the pure rule: words stable across N answers may confirm
  tests/                        the rule against its golden cases, the times a window keeps, and answers that come late
```

Read `gmeet-compatible-buffer.ts` first: its public methods, top to bottom, are the whole life of a window. `submit.ts` and `confirm.ts` hold its two decisions, each a function from a window to a verdict; the buffer carries the verdict out.

No file imports Node, a network library or another module of the bot.

## Who uses what

- **`GmeetCompatibleBuffer`** is the window of the Teams lane in [`mixed-pipeline`](../mixed-pipeline). It behaves as the Google Meet window does: [`gmeet-compatible-buffer.parity.test.ts`](../gmeet-pipeline/src/speaker-streams/tests/gmeet-compatible-buffer.parity.test.ts) in the Google Meet pipeline compares the two. Teams changes three settings: the draft after a confirmed prefix is published at once (`publishTrailingDraftAfterPrefix`), a jump in the input does not close a window because Teams cuts its turns itself (`flushOnInputGap`), and replay runs without the timer (`scheduleSubmissions`).
- **`localAgreement`** is the rule alone, for the lane that owns its window: the chunked transcriber of `mixed-pipeline`. It asks for three equal answers, because on mixed meeting audio two still confirm text that later changes.

## Verify

```bash
pnpm --filter @vexa/transcribe-buffer build
pnpm --filter @vexa/transcribe-buffer test
pnpm --filter @vexa/gmeet-pipeline test    # holds the parity test
```
