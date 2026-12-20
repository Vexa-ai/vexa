- **Bot admission in meeting-api.** Every spawn path reads the account's `bot_limits` from the
  bot-context. With admission `off` (the default) or no `bot_limits`, bots are counted against the
  same cap as before. `shadow` computes the admission ceiling — the largest of the account's own cap, the
  floor, and `peak_factor` (default 1.5) times the account's peak concurrent bots over
  `peak_window_days` (default 30) — and logs it as `bot_admission_decision` without enforcing it.
  `on` counts bots against that ceiling instead. An account with a cap of 0 stays at 0.
  `VEXA_BOT_LIMITS_REQUIRED=on` refuses a spawn with 503 when the bot-context carries no
  `bot_limits`; unset, such a spawn keeps the previous cap.
