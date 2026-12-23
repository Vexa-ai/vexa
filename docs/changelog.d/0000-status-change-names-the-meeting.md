- **`meeting.status_change` says which meeting changed.** Its `data.meeting` held only the bot
  session's `connection_id`; it now also carries the meeting's `id`, `platform`,
  `native_meeting_id` and times, as `meeting.started` and `meeting.completed` do. The fields it had
  keep their values.
