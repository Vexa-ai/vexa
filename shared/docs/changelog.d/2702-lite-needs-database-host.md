- **Lite: a start with no `DB_HOST` stops at once with its reason.** Lite has no database inside it, but
  took `localhost` for one: with no database there it waited a minute and started its services against
  nothing. `make -C meetings/shared/deploy/lite up` sets it as before. With a database of your own, pass
  `-e DB_HOST=<its host>`; if that database is on the host and the container runs on the host's network
  with no `DB_HOST` set, set `DB_HOST=localhost`.
