# golden — transcription.v1 vectors

Conforming examples (the spec, P8). Filename = `<Shape>.<case>.json`; the prefix before the first dot
is the `$def` the vector must conform to.

- `Request.minimal` — the parts every request has · `Request.full` — every optional part and the token ·
  `Request.fallback` — WAV and `json`, for a backend that refuses FLAC and verbose_json.
- `Answer.segments` — two segments with scores and words · `Answer.empty` — no speech in the window ·
  `Answer.text-only` — the least a backend may answer, to either `response_format`.
- `Error.busy` — the service is full and says when to come back · `Error.unauthorized` — a wrong or
  missing token · `Error.verbose-json-refused` and `Error.flac-refused` — another backend's refusals that
  make the bot ask for `json` and send WAV.
