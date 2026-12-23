- **meeting-api and admin-api accept any character in the database user and password.** They put
  `DB_USER` and `DB_PASSWORD` into the connection address as they were, so `@`, `:`, `/`, `?`, `#` or
  `%` in one broke the address or sent a different password. These two services now percent-encode
  both; set the plain value in `DB_PASSWORD`. A `DATABASE_URL` you set yourself is taken as it is.
