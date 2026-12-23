- **One count of an account's running bots.** New runs and runs started with `continue_meeting` are
  counted together, one start of an account at a time, and a bot in `needs_help` counts. A start that
  waits more than 10 s for another one of its account answers `503` with `Retry-After`.
  `PUT /meetings/{platform}/{native_meeting_id}/intent` answers `409` unless the meeting is still a plan.
- **A `requested` meeting that has no bot holds no seat.** A meeting's session is now stored with its
  row. A `requested` meeting with no session and no change for an hour is not counted and not listed by
  `GET /bots/status`; stopping it ends it. `RECONCILE_END_OLD_UNSTARTED=1` (off by default) lets the
  reconcile sweep end such meetings too.
  A new start by the same account in that meeting's room ends it as well, and runs. The stored sign-in
  (`BOT_AUTHENTICATED`) stays with such a meeting: a start that uses it in that room answers `409` until
  the owner stops the meeting.
- **A bot that never started.** When the create call gets no answer and the runtime reports that the bot
  did not start, the meeting ends at once, whichever comes first. The bot's workload is deleted then, and
  also when the runtime refuses the start; a bot that comes up later all the same is stopped.
- **A stop and the end of a recording.** A stopping meeting is reconciled 45 s after its stop
  (`STOP_RECONCILE_GRACE_S`). Each recording chunk its bot uploads renews that, up to 125 s after the
  stop (`STOP_RECONCILE_MAX_S`); no other write does.
- **When you upgrade.** The count holds once every replica of meeting-api runs this version. Until then
  starts handled by the earlier one are counted in its way, so an account can go over its limit.
