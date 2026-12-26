# bots

A meeting's bots: starting one, following its status to an end, and what it signs in as and runs.

`spawn/` uses the other folders. They read little from it: `lifecycle/` the marks a start leaves on the meeting row and its
timings, `bot_accounts/` and `session_profile/` how a workload is made and where a stored session is.

| File | What it is |
|---|---|
| `spawn/` | `POST /bots`: from a request for a bot to a running one |
| `lifecycle/` | a meeting's status, moved only by evidence from the bot and the runtime (lifecycle.v1) |
| `commands/` | commands to a running bot (acts.v1), and what became of them |
| `hot/` | what each launch runs: its join module, its capture script and its values, from one signed rollout (bot-hot.v1) |
| `authority/` | asks a separate service of the operator whether a bot may start, and each minute whether it may go on (service-authority.v1) |
| `bot_accounts/` | saved signed-in browser profiles a bot joins as |
| `session_profile/` | an authenticated bot's browser session, read at launch and written back at the end |
| `workloads/` | the runtime, as this service asks it: start, look at and remove one workload (runtime.v1) |
| `transcription_language.py` | the language a bot transcribes in (transcription-language.v1) |
| `voice.py` | whether the bots of this deployment have a voice (`VEXA_BOT_VOICE`) |
