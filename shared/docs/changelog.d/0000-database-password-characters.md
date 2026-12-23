- **meeting-api and admin-api accept any character in the database user and password.** They put
  `DB_USER` and `DB_PASSWORD` into the connection address as they were, so `@`, `:`, `/`, `?`, `#` or
  `%` in one broke the address or sent a different password. These two services now percent-encode
  both; set the plain value in `DB_PASSWORD`. **If you had written it percent-encoded to get round
  this, write it plain now.** Only these two services encode it: a flows service you run yourself from
  the same setting still takes it raw, so there it must hold no reserved character. A `DATABASE_URL`
  you set yourself is taken as it is.
