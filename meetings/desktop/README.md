# Desktop

The whole of meetings as one process on one machine, with no Docker and no database: it takes the sound the browser
extension captures and gives back the text and the recording.

## Why it exists

To try meetings, or to work on transcription, a person should not have to run six services. Desktop runs the same modules
as the Bot in one process. It is not part of the hosted path.

## The picture

None of its own: it takes the place of every service between the extension and transcription.

## How it works

1. The extension opens a session and sends sound and events over a socket on port 9099.
2. Google Meet's sound goes to the per-channel pipeline, any other to the mixed one; both are modules of the Bot.
3. The text goes out live on `/ws` and is read back at `/transcripts/{platform}/{id}`.
4. Recording chunks on the same socket are put together into one file, served with a small player page.

### Who may reach it

Both ports, 9099 and 8056, listen on `127.0.0.1` only. Desktop has no sign-in: whoever reaches it reads everything, so
only this machine reaches it. It answers its own page, a page served from this machine and the extension, and no page of
another site (`403`, and the sockets do not open). To use it from another machine, open a tunnel to it, or set
`VEXA_DESKTOP_HOST=0.0.0.0` (`startDesktop({ host })` wins over it) and let everyone on the network in.

## The tree

```
desktop/
├── README.md
├── scripts/check-isolation.js   every import is this package's, Node's or a declared dependency
└── src/
    ├── desktop.ts           startDesktop: the two ports, and what each message starts
    ├── recording-sink.ts    chunks in, one file out
    ├── access.ts            which pages may ask, and who may read a meeting: here, the one person at this machine
    └── tests/               the rules above, among them: another machine is refused, another site's page is refused
```

## Doors and seams

| Direction | The other side | By which contract |
|---|---|---|
| in | the extension, on this machine | `capture.v1`, `recording.v1` |
| out | a page or a program on this machine | [`transcript.v1`](../shared/contracts/transcript.v1), over `/ws` and `/transcripts`; a fault or a silent session as a `health` frame |
| out | a transcription service, at `TRANSCRIPTION_SERVICE_URL` | [`transcription.v1`](../shared/contracts/transcription.v1) |

## What it does not do

- It keeps transcripts in memory only: they end with the process.
- It sends no bot. It hears only the tab the extension captures.
- It serves nobody but the person at the machine.

## Run and check it alone

```
pnpm --filter @vexa/desktop dev
pnpm --filter @vexa/desktop test
```

`src/tests/desktop-e2e.live.test.ts` speaks to a real transcription service and skips without `VEXA_TX_KEY` and `EVAL_CACHE`.
