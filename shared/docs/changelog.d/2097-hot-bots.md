- **Change how meeting bots join, transcribe and name speakers without a new image.** The join module and
  the script bots inject into the meeting page can be published as signed bundles, and about 75 joining,
  transcription, naming and capture values can be set within bounds, for test rooms, chosen people or
  workspaces, a share of launches, or everyone; one language can have its own transcription window. A bot checks every bundle against keys in its image and runs
  its own code when anything does not check out; a variant that joins badly stops being chosen. Off unless
  `VEXA_BOT_HOT_SOURCE` names the source (`s3`, or a deployment's own as `module:factory`); a named source that cannot be
  loaded stops meeting-api at start. See `core/meetings/contracts/bot-hot.v1`.
- **In every bot, also with hot bots off:** on Microsoft Teams the bot keeps the meeting from switching to audio codecs whose frames it
  cannot read (it changes the calling configuration the Teams page receives), and the times of
  captured audio no longer fall behind after a page has stalled; Zoom links of the forms `/s/` and `/w/` join as `/j/` does. `VEXA_MEET_RESPAWN_DELAYS_S` with a value that is no finite
  number is ignored.
- **In meeting-api, also with hot bots off:** a launch that takes a planned meeting (one made `idle` or
  `scheduled` again with `PUT /meetings/{platform}/{native_meeting_id}/intent`) moves the earlier run's
  `completion_reason`, `failure_stage` and `failure_reason` to `completion_history`, as a continued meeting does,
  instead of carrying them into the new run. A meeting follows its newest bot only: a late report from a bot that
  a newer launch replaced (a continued meeting, a claimed plan, a Meet respawn) is acknowledged and not applied.
  A meeting in `needs_human_help`, a
  status older rows still carry, counts as having a bot in it everywhere meeting-api asks: the
  bundle export, the transcript import and the reconciliation of stale rows, as the auto-join and the live feed already did.
