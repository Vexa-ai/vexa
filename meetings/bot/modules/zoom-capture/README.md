# zoom-capture

**One idea:** inside a Zoom web page, say who is speaking and what is written in the chat. It captures no audio of its own: the audio comes from `mixed-capture-core`.

Page code: no Node, no Playwright, no imports from outside the package.

## Layout (the same in every capture module)

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| speakers | `src/speakers.ts` | the name Zoom shows as the active speaker, on each change |
| naming | `src/naming.ts` | audio track ↔ name by votes (pure logic) |
| chat | `src/chat/index.ts` | the chat's door |
| | `src/chat/selectors.ts` | where Zoom keeps the message list, a message, its sender and text |
| | `src/chat/reader.ts` | emit each new chat message |

No `capture.ts` and no `audio.ts`: the host composes the stream from `mixed-capture-core`'s audio and these hints. No `chat/send.ts`: this module does not write to Zoom's chat.

## Reading order
`speakers.ts` → `naming.ts` → `chat/reader.ts`.

## Dependencies point inward
`naming.ts` imports nothing and touches no DOM. `speakers.ts` and `chat/reader.ts` do not know each other.

## Tests (each folder's own `tests/`)

- `src/tests/speakers.test.ts`, `src/chat/tests/reader.test.ts`
- `src/tests/naming.golden.test.ts`

## Verify

```bash
pnpm --filter @vexa/zoom-capture build
pnpm --filter @vexa/zoom-capture test
node scripts/check-isolation.js    # imports only what it declares
```
