- **One credential broker** — the brain and the meetings run the same broker (`broker/`). Saved bot sign-ins move with one
  command and back, and one broker can serve both sides. See [upgrading](/upgrade-to-1-0).
- **A broker for a service of your own** — with `VEXA_CONNECTIONS_ROUTES=own` it answers the calls of release 0.15 about connections,
  Git and mail, from the same store; without it such a call is told the setting. The signals key and its route are gone.
- **The brain's edge** — its rules are files with a test for every request, and its image carries them.
- **A signed list of services** — services can be added without a new image (`VEXA_CONNECTIONS_OUTSIDE_LIST`).
- **Mail as a declared service** — a connection can read mail messages and make drafts by its record alone. A draft is made once
  and never sent.
