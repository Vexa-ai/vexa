- **Bot limits reach meeting-api as one object.** admin-api's internal bot-context now carries
  `bot_limits` (version 1): the account's current concurrent-bot cap and the deployment's admission
  settings, set only in the environment as `VEXA_BOT_ADMISSION_*` (`MODE` off, shadow or on;
  `FLOOR`, `PEAK_FACTOR`, `PEAK_WINDOW_DAYS`, `BOOKING_MIN_LEAD_S`, `MAX_BOOKED_PER_SLOT`,
  `BOOKINGS_PER_HOUR`, `QUEUE`). Unset, `MODE` is off and bot starts behave exactly as before.
