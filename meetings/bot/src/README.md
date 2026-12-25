# @vexa/bot — src

The bot worker's source. The orchestrator depends only on its ports and the contract types; everything that
touches a browser, Redis or HTTP stands in a folder of its own and is connected in `index.ts`, which the
container starts (`main`).

| Folder | What it is |
|---|---|
| [`config/`](config/README.md) | what the bot is told at start, and the shapes it speaks |
| [`orchestrator/`](orchestrator/README.md) | one meeting as a state machine, from joining to left |
| [`wiring/`](wiring/README.md) | where ports get their real implementation |
| [`join/`](join/README.md) | getting into the meeting, and why not when it failed |
| [`sources/`](sources/README.md) | the official ways in: the platform hands over the sound, and no browser opens |
| [`capture/`](capture/README.md) | audio, speakers and chat between the page and the bot |
| [`refusal/`](refusal/README.md) | which captured sound may go on to anything that copies, sends or stores it |
| [`transcription/`](transcription/README.md) | audio in, transcript segments out |
| [`recording/`](recording/README.md) | the meeting's recording, voice notes, and speech played into a meeting |
| [`session/`](session/README.md) | a bot account's signed-in browser profile |
| [`telemetry/`](telemetry/README.md) | the tape of a session, for replay |
| [`hot/`](hot/README.md) | what a launch may change without a new image |
| [`adapters/`](adapters/README.md) | the live transports: Redis, HTTP, LiveKit |

Read `index.ts`, then `orchestrator/`, then the folder you need.

Tests stand in `tests/` beside the code they test and run through `tsx` with no compile step:
`npx tsx src/<folder>/tests/<name>.test.ts` for one, `npm test` for all.
