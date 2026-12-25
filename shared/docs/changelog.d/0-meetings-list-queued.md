- **A bot request waiting for a free place stays in the meetings list.** `exclude_planned=true` on `GET /bots`
  and `GET /meetings` now returns `queued` meetings, which it left out before; a caller that pages its history
  sees these rows.
