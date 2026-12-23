- **Deleting an account also erases its recording files.** `DELETE /admin/users/{id}` has the meetings
  service erase the person's recordings, transcripts and related files first, and deletes nothing until that
  is confirmed (`502`; `409` while one of their bots is in a meeting). admin-api needs `MEETING_API_URL`,
  which compose, Helm and Lite set; without it the files stay, as before, and the log says so. It
  waits for the meetings service with no database transaction open, so a long erase is not cut off by the
  database's idle limit; a repeated call skips the meetings already erased; and a meeting added meanwhile
  answers `409` and keeps the account. Give each install its own recordings bucket: files go by account number.
