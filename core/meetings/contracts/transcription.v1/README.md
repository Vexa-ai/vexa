# transcription.v1 — what a meeting bot sends to a transcription service, and what it reads back

A meeting bot sends each window of speech to a transcription service and gets text back. The wire is
the OpenAI audio API, `POST /v1/audio/transcriptions`; this contract is the part of it the bot uses.

| Side | Where |
|---|---|
| sends the request, reads the answer | [`@vexa/transcribe-whisper`](../../modules/whisper) `TranscriptionClient` |
| answers | [`transcription`](../../services/transcription), or any OpenAI-compatible backend the deployment or a customer configures |

## The request

`Request` is `multipart/form-data`: the audio in `file`, and text parts. In the schema and the goldens
it is written as JSON, the audio part without its bytes. `max_speech_duration_s` and
`min_silence_duration_ms` are not in the OpenAI API; the bot sends them only when they are configured.

The bot asks for the richest form first and steps down when a backend refuses it with a `400`, for
that request and every later one:

- a body naming `verbose_json` → `response_format` becomes `json`;
- a body naming the audio format → the audio becomes WAV.

## The answer

`Answer` (to `verbose_json`) has the segments, their scores and their words. The bot drops segments
the scores mark as invented and joins the text of the rest. `TextAnswer` (to `json`) is text alone.
Both are open: a service may send more, and the bot reads only the fields named here. No speech is
not an error: it is an `Answer` with an empty `text` and no segments.

## The errors

| Status | What the bot does |
|---|---|
| `429`, `503`, a `5xx` whose body says it is overloaded | holds every request for `Retry-After` (its own backoff without one), then retries |
| any other `5xx` | retries with backoff |
| `401`, `403`, `402`, any other `4xx` | gives up on the request and reports the fault |

## Goldens

[`golden/`](golden/) are the spec. `node validate.mjs --check` (`gate:schema`) checks them against the
schema, and both sides are tested against the same files: the client in
[`contract.test.ts`](../../modules/whisper/src/contract.test.ts), the service in
[`test_contract.py`](../../services/transcription/tests/test_contract.py). Sealed in
`contracts.seal.json`.
