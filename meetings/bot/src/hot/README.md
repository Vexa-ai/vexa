# hot — what a launch may change without a new image

meeting-api may send a launch a hot configuration (the bot-hot.v1 contract): settings within bounds, a join
policy within bounds, and signed bundles of join or capture code. This folder is the bot's side of that
contract, and the bot is its last check. Whatever goes wrong here, the image's own value or the image's own
code runs. Nothing in this folder can stop a bot.

| File | Why it exists |
|---|---|
| `env.ts` | Reads the hot configuration and applies it to the environment. `src/index.ts` imports it first: other modules read the environment as they load. |
| `types.ts` | The shape of the values a launch may carry. |
| `join-policy.ts` | Holds a join policy to the bounds of the join module in the image. |
| `confirm.ts` | Before a bundle is loaded, asks meeting-api what to run now. |
| `signed-bundle.ts` | Loads signed code: checks signature, digest and join API version, or falls back to the image. |
| `report.ts` | When audio first flowed, for the hot report. |
