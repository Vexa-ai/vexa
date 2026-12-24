# config

What the bot is told at start, and the shapes it speaks at its edges. Nothing here does work.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door: every name another folder may import. |
| `config.ts` | invocation.v1: the `Invocation` type, validation against the published schema, and the platform predicates that pick the capture lane. |
| `language-setting.ts` | The rule of a transcription-language setting: what is valid, and which mode it names. The invocation and the `reconfigure` act are both held to it. |
| `lane-tuning.ts` | The transcription lane's tuning read from `BOT_*` variables, one table of knobs. |
| `contracts.ts` | TypeScript mirrors of lifecycle.v1, acts.v1 and transcript.v1, and the lifecycle transition table. |

The JSON schemas under `meetings/shared/contracts/` are the runtime truth: `config.ts` loads
`invocation.schema.json` by path and `contracts.ts` mirrors the others.
