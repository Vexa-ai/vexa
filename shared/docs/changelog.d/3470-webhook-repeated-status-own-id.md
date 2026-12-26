- **A bot that asks for help a second time sends a webhook with an id of its own.** When one bot run
  enters the same status again (for example `needs_help`, then the waiting room, then `needs_help`), the
  later `meeting.status_change` now carries an `event_id` of its own, so a receiver that drops repeats by
  `event_id` keeps it. A resend of one move still carries the same id, and a run's first entry into a
  status keeps the id it had. While this version rolls out, a resend of such a second entry may arrive
  once with each id.
