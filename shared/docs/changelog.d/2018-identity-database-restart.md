- **Sign-in and key checks survive a database restart.** The identity service used connections the database had closed, so
  the first requests after a restart failed once. Each connection is now checked before it is used.
