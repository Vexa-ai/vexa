- **Upload a recording as a meeting (#1694).** `POST /meetings/upload` turns a recording no bot joined
  (a phone call, a meeting in a room) into a meeting, transcribed by this deployment's backend, with
  no speakers separated. `participants` keeps the names of who was there. Off unless `VEXA_FEATURES` switches on `meeting_upload`. See
  [Upload a recording](/api/meetings#upload-a-recording).
