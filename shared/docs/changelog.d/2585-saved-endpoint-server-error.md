- **Saving a transcription endpoint that answers 5xx says it is unreachable.** The check made when a
  person saves their own speech endpoint took a 5xx answer as working; it now answers
  `probe: {"ok": false, "kind": "unreachable"}`, and the endpoint is still saved.
