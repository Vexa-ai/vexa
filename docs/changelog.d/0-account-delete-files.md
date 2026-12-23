- **Deleting an account also erases its recording files.** `DELETE /admin/users/{id}` has the meetings
  service erase the person's recordings, transcripts and related files first, and deletes nothing until that
  is confirmed (`502`; `409` while one of their bots is in a meeting). admin-api needs `MEETING_API_URL`,
  which compose, Helm and Lite set; without it the files stay, as before, and the log says so.
