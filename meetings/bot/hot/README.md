# bot/hot — what may change on a running deployment without a new image

- `settings.bounds.json` — the ONE table of hot settings: group, name, the environment variable the code
  reads, type, the image's value and the bounds; `per_language`: a rollout may give it another value for
  one language; `off`: one value outside `min` to `max` that is taken too, and switches the setting off; `hot: false`: only the deployment's environment sets it, a launch never does. That marks a
  value that changes what a customer is billed or limited to, what is recorded or kept, or what people in the
  meeting are told (today `capture.aloneSilenceWindowMs`: how long a bot stays alone is billed time). The bot
  drops such a value from a launch, meeting-api refuses a rollout that names one, and `bot-hot` refuses to
  sign one. The bot (`src/hot/env.ts`) and meeting-api (`bot_hot`) both read this file. Add a setting here, and read
  its variable at the place it is used.
  Values that change billed time and are hot all the same. A rollout gives customers a new one only on the
  operator's own decision:
  - `capture.maxActiveMs`: the longest a bot stays in a meeting. A caller's `automatic_leave.max_bot_time` can
    only shorten it: meeting-api sends such a launch the smaller of the two in place of this value.
  - `capture.neverHeardWindowMs`: how long a bot that has heard nobody yet waits on Zoom, Teams and Jitsi. A caller's
    `automatic_leave.max_time_left_alone` wins over it. When `capture.maxActiveMs` is shorter, that ends the meeting first.
  - `capture.peopleStillHereWindowMs`: how long silence may last while the meeting page names somebody besides the bot
    (Teams and Google Meet count the page's people). 0, the image's value, is off; when on, from 600000 to 7200000. A
    caller's `automatic_leave.max_time_left_alone` wins over it, and `capture.maxActiveMs` still ends the meeting.
  - `removalReads`, `removalMisses`, `notJoinedReads` and `removalGraceMs` of the joining table: how long after its removal,
    or after the end of the call, a bot still counts itself in the meeting.
- `keys.json` — the public keys a hot bundle must be signed by, and where bundles may be fetched from.
  Empty in the repository: a stock image runs only its own code.
- `capture-api.json` — the version of the surface between the bot and the page capture script. Raise it
  when the bot starts to need something an older script does not have.

- Most variables of the table are not passed on by Compose, Helm or Lite: a launch sets them. Those a deployment sets for
  its bots are in the documentation's configuration page.
- Two values that must keep an order are checked together where they are read, with a warning in the bot's log. In the
  wrong order both take the image's own values:
  - `teams.sttRetryBaseMs` may not exceed `teams.sttRetryMaxMs`;
  - `transcription.sttMinTimeoutMs` may not exceed `transcription.sttTimeoutSec`;
  - `transcription.sttOverloadPauseBaseMs` may not exceed `transcription.sttOverloadPauseMaxMs`;
  - `transcription.quietVoiceRms` may not exceed `transcription.silentSegmentRms`.
- `mixed.jitsiHintCuts: "off"` stops the speaker hint from splitting a finished turn between its speakers on Jitsi. Such turns are
  then named by the rules of a platform whose hint is only a tile that lights.
- `transcription.languageRecheckSec`: 0 is off, and a value under 10 counts as 10.

The joining retries and timeouts have their own table, beside the code that reads them:
`meetings/bot/modules/join/src/join-policy.bounds.json`.

How a value reaches a bot: [`bot-hot.v1`](../../shared/contracts/bot-hot.v1/README.md).
