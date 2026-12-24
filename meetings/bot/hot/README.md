# bot/hot — what may change on a running deployment without a new image

- `settings.bounds.json` — the ONE table of hot settings: group, name, the environment variable the code
  reads, type, the image's value and the bounds; `per_language`: a rollout may give it another value for
  one language; `hot: false`: only the deployment's environment sets it, a launch never does. That marks a
  value that changes what a customer is billed or limited to, what is recorded or kept, or what people in the
  meeting are told (today `capture.aloneSilenceWindowMs`: how long a bot stays alone is billed time). The bot
  drops such a value from a launch, meeting-api refuses a rollout that names one, and `bot-hot` refuses to
  sign one. `capture.neverHeardWindowMs` is the one exception: how long a bot that never heard anybody waits is
  billed time too, and it is hot, so that it can be changed without a release. Give customers' bots a new value
  only when the operator of the deployment has decided so. The bot (`src/hot/env.ts`) and meeting-api (`bot_hot`)
  both read this file. Add a setting here, and read its variable at the place it is used.
- `keys.json` — the public keys a hot bundle must be signed by, and where bundles may be fetched from.
  Empty in the repository: a stock image runs only its own code.
- `capture-api.json` — the version of the surface between the bot and the page capture script. Raise it
  when the bot starts to need something an older script does not have.

The joining retries and timeouts have their own table, beside the code that reads them:
`meetings/bot/modules/join/src/join-policy.bounds.json`.

How a value reaches a bot: [`bot-hot.v1`](../../shared/contracts/bot-hot.v1/README.md).
