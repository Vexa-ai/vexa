# meeting-api tests: fixtures

Data files the meeting-api tests read.

- `outbound-url-vectors.json` — the table both outbound URL guards are held to: the Python `ssrf.py`
  (here, `vexa_meeting_api/events/webhooks/ssrf.py`, one of its vendored copies) and the TypeScript
  `url-guard.ts` in `@vexa/transcribe-whisper`. A byte-identical copy of the golden of
  `meetings/shared/contracts/outbound-url.v1`, where the rule and its canonical `ssrf.py` live; another sits
  beside the whisper package's test. `shared/checks/parity.json` (fact `outbound-url-vectors`) fails the
  build when a copy differs. Read by `tests/test_outbound_url_vectors.py`.
- `webhook-wire-golden.json` — what the customer endpoint, the legacy system target and a
  named system target received from one fixed lifecycle run (`tests/webhook_wire_scenario.py`,
  clock frozen) on the source from before named targets received `meeting.started`.
  `tests/test_system_webhook_targets.py` holds today's customer and legacy bodies byte-equal to it.
  Re-record only for an intended change to those bodies: run the scenario script on the old source.
