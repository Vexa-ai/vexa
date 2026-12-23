- **A delivered transcript with one refused chunk can read `partial` instead of `failed`.** Set
  `VEXA_TRANSCRIPTION_OUTCOME_PARTIAL=true` on meeting-api and `service_provenance.transcription_outcome`
  keeps `failed` for meetings with no transcript at all; a finalize that failed and was completed by a
  later flush is corrected on the meeting. Off by default: whatever reads the value must accept
  `partial` first.
