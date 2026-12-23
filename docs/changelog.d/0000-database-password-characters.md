- **A database password may hold any character.** meeting-api and admin-api put `DB_USER` and
  `DB_PASSWORD` into the connection address as they were, so `@`, `:`, `/`, `?`, `#` or `%` in one
  broke the address or sent a different password. Both are now percent-encoded there; set the plain
  value in `DB_PASSWORD`. A `DATABASE_URL` you set yourself is taken as it is.
