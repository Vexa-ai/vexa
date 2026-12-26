- **A log of who read which meeting (#1506).** With `READ_LOG_ENABLED=true` your deployment writes a row when
  somebody opens a meeting, transcript or recording: who, how, what and when, without any text of the meeting. Lists, which
  show names and notes too, are not in it. An instance
  admin searches it with `GET /read-log`, and the owner of a workspace searches that workspace's part. A database trigger
  refuses to change a row, or to remove one before the age you set. The log is off by default, so an upgrade starts
  to collect nothing new. See [Read log](/how-to/read-log).
