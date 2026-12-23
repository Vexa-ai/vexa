# jitsi-capture

**One idea:** inside a Jitsi Meet page, say who is speaking and read and write the chat, from the app's own state where it is there and from the page where it is not. It captures no audio of its own: the audio comes from `mixed-capture-core`.

Page code: no Node, no Playwright, no imports from outside the package.

## Layout (the same in every capture module)

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| speakers | `src/speakers.ts` | the dominant speaker's start and stop |
| chat | `src/chat/index.ts` | the chat's door |
| | `src/chat/selectors.ts` | where the stock chat panel keeps the list, a message, its sender and text |
| | `src/chat/reader.ts` | emit each new chat message |
| | `src/chat/send.ts` | write a message through the conference's own call |

No `capture.ts` and no `audio.ts`: the host composes the stream. No `naming.ts`: Jitsi names the dominant speaker itself.

## Reading order
`speakers.ts` → `chat/reader.ts` → `chat/send.ts`.

## Tests (each folder's own `tests/`)

- `src/tests/speakers.test.ts`, `src/chat/tests/reader.test.ts`

## Verify

```bash
pnpm --filter @vexa/jitsi-capture build
pnpm --filter @vexa/jitsi-capture test
node scripts/check-isolation.js    # imports only what it declares
```
