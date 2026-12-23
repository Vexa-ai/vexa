# meetings/shared/deploy/bank-profile/stub — the bank's services, and the person, in stdlib Python

- `stub.py <mode>` — `stt` (an audio/transcriptions endpoint), `scc` (an admission webhook doing what
  OpenShift's `restricted-v2` SCC does). Each serves TLS from a certificate the profile's corporate CA
  issued.
- `journey.py meeting` — the person's side: a meeting bot to `active` with a transcript segment. Prints
  `RESULT meeting PASS|FAIL …` and exits 0 only on PASS.

Both run in a stock `python:3.12-slim` from a ConfigMap; they need no image of their own.
