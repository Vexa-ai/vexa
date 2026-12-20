- **Booking warm-up in meeting-api, off by default.** With `VEXA_BOT_BOOKING=on`, a planned
  meeting (a `scheduled` row with a start time) is a booking: the auto-join sweep marks each start
  time when it first sees it, and each booked start. A booked bot is admitted like any other bot of
  its account. `VEXA_BOT_BOOKING_WARM_AHEAD_S` publishes the booked bots starting within that window
  as the gauge `vexa_bot_bookings_warm` on `/metrics` (absent, with no HELP or TYPE lines, while
  off), for the capacity reserve to add. `VEXA_BOT_BOOKING_NOSHOW_MAX` (over
  `VEXA_BOT_BOOKING_NOSHOW_WINDOW_DAYS`, default 7) stops warming for an account whose booked bots
  keep not joining.
