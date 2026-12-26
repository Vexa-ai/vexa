# gmeet-capture

**One idea:** inside a Google Meet page, turn what the page gives (one audio element per participant, a glow on the tile of whoever speaks, a chat panel) into one `capture.v1` stream, with the speaker's name stamped on each audio chunk at the moment it is captured.

Page code: no Node, no Playwright. The only dependency is `@vexa/capture-codec` (the `capture.v1` model). Two hosts load it: the bot (injected into the page) and the browser extension.

## Layout (the same in every capture module)

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| capture | `src/capture.ts` | the composition: audio + speakers → `capture.v1` |
| audio | `src/audio.ts` | one 16 kHz PCM stream per participant |
| | `src/pcm-worklet.ts` | the audio-thread node that cuts PCM into fixed blocks |
| speakers | `src/speakers.ts` | who Meet shows as speaking right now |
| naming | `src/naming.ts` | channel ↔ name by energy and glow (pure logic) |
| chat | `src/chat/index.ts` | the chat's door |
| | `src/chat/selectors.ts` | the four lookup layers as tables |
| | `src/chat/text.ts` | how two chat texts are compared |
| | `src/chat/visible.ts` | "could a person see and type into this?" |
| | `src/chat/lookups.ts` | find the message list, composer, send button, toggle |
| | `src/chat/own-lines.ts` | the lines this page sent, so the reader skips their echo |
| | `src/chat/reader.ts` | emit each new line from another participant |
| | `src/chat/send.ts` | write a line; it counts only once it shows in the list |

## Reading order
`capture.ts` → `audio.ts` → `speakers.ts` → `naming.ts`; then `chat/reader.ts` → `chat/lookups.ts` → `chat/send.ts`.

## Dependencies point inward
`capture.ts` imports `audio.ts` and `speakers.ts`; neither imports it. `naming.ts` and `chat/text.ts` import nothing. In `chat/`, `reader.ts` and `send.ts` import `lookups.ts`, `own-lines.ts`; `lookups.ts` imports `selectors.ts`, `visible.ts`.

## Tests (each folder's own `tests/`)

- `src/tests/capture.test.ts`
- `src/tests/naming.test.ts`
- `src/tests/speakers.test.ts`
- `src/chat/tests/reader.test.ts`, `src/chat/tests/send.test.ts`
- `src/chat/tests/locales.test.ts`

Audio wiring and the glow read need a real Meet page; they are checked live, not in these tests.

## Verify

```bash
pnpm --filter @vexa/gmeet-capture build
pnpm --filter @vexa/gmeet-capture test
node scripts/check-isolation.js    # imports only what it declares
```
