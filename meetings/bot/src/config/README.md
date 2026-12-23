# config

What the bot is told at start, and the shapes it speaks at its edges. Nothing here does work.

| File | Why it exists |
|---|---|
| `config.ts` | invocation.v1: the `Invocation` type, validation against the published schema, the two platform predicates that pick the capture lane, and the lane settings read from `BOT_*` variables. |
| `contracts.ts` | TypeScript mirrors of lifecycle.v1, acts.v1 and transcript.v1, and the lifecycle transition table. |

The JSON schemas under `meetings/shared/contracts/` are the runtime truth: `config.ts` loads
`invocation.schema.json` by path and `contracts.ts` mirrors the others.
