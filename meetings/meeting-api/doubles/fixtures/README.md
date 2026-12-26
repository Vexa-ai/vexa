# doubles: fixtures

Data files the meeting-api tests read.

- `outbound-url-vectors.json` — the table both outbound URL guards are held to: the Python one,
  `vexa_shared.outbound_url`, and the TypeScript
  `url-guard.ts` in `@vexa/transcribe-whisper`. A byte-identical copy of the golden of
  `meetings/shared/contracts/outbound-url.v1`, where the rule lives; another sits
  beside the whisper package's test. `shared/checks/parity.json` (fact `outbound-url-vectors`) fails the
  build when a copy differs. Read by `vexa_meeting_api/events/webhooks/tests/test_outbound_url_vectors.py`.
- `meeting-url-redaction-vectors.json`: the table every meeting-link redactor is held to, a byte-identical
  copy of the one in `meetings/bot/modules/join/src/shared/` (parity fact `meeting-url-redaction-vectors`).
  Read by `vexa_meeting_api/doors/outbound/tests/test_meeting_url.py`.
- `teams-native-id-vectors.json`: how a Teams link becomes the meeting's native id, the same table the
  extension reads (parity fact `teams-native-id-vectors`). Read by
  `vexa_meeting_api/bots/spawn/tests/test_teams_native_id_parity.py`.
- `webhook-wire-golden.json` — what the customer endpoint, the legacy system target and a
  named system target received from one fixed lifecycle run (`doubles/webhook_wire_scenario.py`,
  clock frozen) on the source from before named targets received `meeting.started`.
  `vexa_meeting_api/events/webhooks/system/tests/test_targets.py` holds today's customer and legacy bodies byte-equal to it.
  Re-record only for an intended change to those bodies: run the scenario script on the old source.
