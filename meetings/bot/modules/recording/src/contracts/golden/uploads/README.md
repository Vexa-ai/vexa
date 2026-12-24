# recording/src/contracts/golden/uploads

One recording upload per file, as it goes over HTTP: the route, the plain form `fields`, the JSON `metadata`
part, and the `file` part. The senders' tests (`src/tests/uploads.test.ts` here, and
`meetings/bot/src/telemetry/tests/upload.test.ts` for the `tape-*` ones) hold what they post to these, and
meeting-api's `outputs/recordings/tests/test_upload_goldens.py` posts them to its routes and reads what was
stored. Change a field here and in both. `settle-tape.json` is not an
upload but the JSON `body` of the bot's last word on a tape that it sent in numbered parts.
