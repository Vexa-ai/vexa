- **Meetings can be erased by age, and held from deletion.** Set a number of days for the installation
  (`MEETING_RETENTION_DAYS`), an account or a workspace, and finished meetings older than it are erased. A legal hold
  on a meeting, an account or a workspace refuses every deletion until it is lifted. Nothing is erased by age until you
  set one. Deleting a meeting now also erases the invited people, `metadata`, the document links,
  the calendar event's text and the texts that explain a failure. The upgrade adds two tables and a trigger to the database. See
  [Retention and legal hold](/how-to/retention).
  Identity's schema step makes them; until it has, the Meeting API is not ready and gets no requests. Place no hold until
  every Meeting API replica runs this version: an older one still deletes the transcript and files of a held meeting.
