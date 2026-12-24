# transcription/lanes

One file per way of telling a meeting's speakers apart. Each builds a `BotPipeline` (`../lane.ts`) over an engine
module; `../bot-pipeline.ts` picks one by platform.

| File | Why it exists |
|---|---|
| `per-channel.ts` | Google Meet, Zoom, Nextcloud Talk, a call, a voice note: one channel is one speaker. |
| `teams.ts` | Teams: one mix, split by the RTP contributing source of each stretch; its own window settings. |
| `mixed.ts` | Jitsi, Telemost: one mix, cut into speakers by a segmentation model and named from hints. |
