# zoom-capture

**One idea:** inside a Zoom web page, say who is speaking, read the chat, and write a line to everyone in it. It captures no audio of its own: the audio comes from `mixed-capture-core`.

Page code: no Node, no Playwright, no imports from outside the package.

## Layout (the same in every capture module)

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| speakers | `src/speakers.ts` | the name Zoom shows as the active speaker, on each change; for who asks (`onScan`), everything it shows at each poll |
| naming | `src/naming.ts` | audio track ↔ name by votes (pure logic) |
| chat | `src/chat/index.ts` | the chat's door |
| | `src/chat/selectors.ts` | where Zoom keeps the chat button, the message list, a message, its sender and text |
| | `src/chat/panel.ts` | whether the chat panel is open, and opening it |
| | `src/chat/message.ts` | one message element to its sender and text |
| | `src/chat/list.ts` | the lines the list has in the page now |
| | `src/chat/order.ts` | which of them are new, by where they stand (pure logic) |
| | `src/chat/words.ts` | how two chat texts are compared |
| | `src/chat/own-lines.ts` | the lines this page sent, so the reader can say which are its own |
| | `src/chat/reader.ts` | emit each new chat message, and say whether the chat can be read |
| | `src/chat/recipient.ts` | whom a line goes to, and choosing everyone |
| | `src/chat/send.ts` | write a line; it counts only once it shows in the list |
| | `src/chat/wait.ts` | ask until the answer is yes |

No `capture.ts` and no `audio.ts`: the host composes the stream from `mixed-capture-core`'s audio and these hints.

Messages are in Zoom's page only while the chat panel is open. The bot asks the reader to open it and to keep it open
(`openPanel`); the browser extension does not, as the panel there is its user's. `onReadable` says when the chat can be
read and when it no longer can. What the reader and the sender log holds no name and no text.

**Which lines are new.** Zoom's lines carry a time of day to the minute, which does not say whether one was written before
the bot came. So a line in the list at the reader's first look is reported as `standing`, and one that appears below it
later is new. The list keeps only a part of itself in the page: an old line that scrolls into view above the known ones is
`standing` too.

**A line goes to everyone or not at all.** The sender reads the control beside the field; when it names one person it
chooses everyone, and when it cannot it sends nothing (`chat_restricted`).

The chat button, `.new-chat-message__container`, `.chat-item__sender` and `.chat-rtf-box__display` were once read off
Zoom's own page. Neither the reader nor the sender has been tried in a live meeting: `getState()` gives the structure the
reader sees.

## Reading order
`speakers.ts` → `naming.ts` → `chat/panel.ts` → `chat/message.ts` → `chat/list.ts` → `chat/order.ts` → `chat/reader.ts` → `chat/recipient.ts` → `chat/send.ts`.

## Dependencies point inward
`naming.ts` and `chat/order.ts` import nothing and touch no DOM. `speakers.ts` and `chat/` do not know each other.

## Tests (each folder's own `tests/`)

- `src/tests/speakers.test.ts`, `src/chat/tests/reader.test.ts`, `src/chat/tests/order.test.ts`, `src/chat/tests/send.test.ts`
- `src/tests/naming.golden.test.ts`

## Verify

```bash
pnpm --filter @vexa/zoom-capture build
pnpm --filter @vexa/zoom-capture test
node scripts/check-isolation.js    # imports only what it declares
```
