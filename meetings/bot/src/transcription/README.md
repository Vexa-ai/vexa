# transcription

Captured audio goes in, transcript.v1 segments come out, and every stretch that could not be transcribed is
reported on the meeting's last lifecycle event.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door. |
| `live-pipeline.ts` | What starts after admission: capture, recording, engine. Its start always resolves. |
| `bot-pipeline.ts` | Picks the lane for the platform and wires the speech service and the transcript sink into it. |
| `lane.ts` | What every lane offers the capture side: frames and naming evidence in, missing audio out. |
| `lanes/per-channel.ts` | Google Meet, Zoom, Nextcloud Talk, a call, a voice note: one channel is one speaker. |
| `lanes/teams.ts` | Teams: one mix, split by RTP contributing source; its own window settings. |
| `lanes/mixed.ts` | Jitsi: one mix, cut into speakers by a segmentation model, named from hints. |
| `segments.ts` | Each lane's segment becomes a transcript.v1 segment; an unnamed speaker becomes blank. |
| `stt.ts` | The speech-to-text call, built from the invocation. |
| `language.ts` | The live language setting, and the transcribe call that honours it. |
| `stop-budget.ts` | A stopping bot waits a bounded time for its lane; the rest is recorded as missing. |
| `stt-faults.ts` | Collects the speech service's refusals, so an empty transcript says why it is empty. |
| `empty-transcript.ts` | A call that ends with no words logs one line of counts that says which step brought nothing. |
| `transcript-gaps.ts` | Collects the stretches of audio that were given up. |

Read `live-pipeline.ts`, `bot-pipeline.ts`, `lane.ts`, one of `lanes/`, then `stt.ts`.

## Transcription language

The setting is `{language, allowedLanguages}` (`transcription-language.v1`); a code is `^[a-z]{2,3}$`.

| Mode | Setting | Every STT call |
|---|---|---|
| auto | no language, empty list | carries no language |
| forced | language, empty list | pinned to `language` |
| restricted | non-empty list | one entry: pinned to it. Several: unpinned; a detection outside the list (or none) is re-run on the same audio pinned to the fallback — `language` when set, else the first entry. Each fallback is counted and logged. |

`invocation.v1` seeds it; an off-contract pair (non-code, language outside a non-empty list) fails
boot with `validation_error`. An `acts.v1` `reconfigure` replaces each field it carries — a present
`language` sets it (`null` clears), a present `allowedLanguages` sets it (`[]` clears), an absent key
keeps that field. The next STT call uses the new setting; calls in flight finish with the old one. A
malformed act is refused with a `console.error` naming why and changes nothing. `task: translate`,
from the invocation or a `reconfigure`, asks the STT for English; an absent `task` keeps the running
one, and an unknown one is reported and ignored. The mixed (Jitsi) lane
reads the pinned language per turn for its segment stamp and language-probability gate.

Log lines: `[bot] transcription language: <summary> (invocation)` at boot and
`[bot] transcription language: <old> → <new> (reconfigure)` per applied change, where a summary is
`auto` · `forced de` · `restricted [de,en] fallback de`. With the capture-signal recorder on, each
setting is also an observation (`source: 'transcription-language'`, `{language, allowedLanguages, cause}`).
