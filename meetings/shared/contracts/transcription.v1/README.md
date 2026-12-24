# transcription.v1 — what a meeting bot sends to a transcription service, and what it reads back

A meeting bot sends each window of speech to a transcription service and gets text back. The wire is
the OpenAI audio API, `POST /v1/audio/transcriptions`; this contract is the part of it the bot uses.

| Side | Where |
|---|---|
| sends the request, reads the answer | [`@vexa/transcribe-whisper`](../../../bot/modules/whisper) `TranscriptionClient` |
| answers | [`transcription`](../../../transcription), or any OpenAI-compatible backend the deployment or a customer configures |

## The request

`Request` is `multipart/form-data`: the audio in `file`, and text parts. In the schema and the goldens
it is written as JSON, the audio part without its bytes. `max_speech_duration_s` and
`min_silence_duration_ms` are not in the OpenAI API; the bot sends them only when they are configured.

The bot asks for the richest form first and steps down when a backend refuses it. A refusal is any
`4xx` other than `401`, `402`, `403` and `429` whose body, in any case, holds:

- `verbose_json` → `response_format` becomes `json`;
- otherwise `flac`, `format`, `decode`, `unsupported`, `invalid audio` or `invalid file`, while the audio
  is FLAC → the audio becomes WAV.

The request is sent again in the new form at once, without using up a retry, and every later request
keeps that form.

## The answer

`Answer` is valid to either `response_format`, and `text` alone is enough. Segments with their scores
and words make a better transcript: the bot drops segments the scores mark as invented and joins the
text of the rest. What a missing field reads as:

| Missing | Reads as |
|---|---|
| `segments` | none: `text` is taken as it is, untimed and unscored |
| `language` | the `language` the request asked for, else `unknown` |
| `language_probability`, `duration` | `0` |
| a segment's score | not judged |
| a segment's `words` | no word times |

A service may send more, and the bot reads only the fields named here. No speech is not an error: it is
an `Answer` with an empty `text` and no segments.

## The errors

The first row that matches is what the bot does. It tries a request up to four times by default.

| Answer | What the bot does |
|---|---|
| `401`, `402`, `403` | gives up on the request and reports the fault |
| `429`, `503`, or a `5xx` whose body holds `429`, `saturat`, `rate limit`, `too many requests`, `overload` or `capacity` | the service is overloaded: holds every request of the bot for `Retry-After`, at most 120 s, or for its own backoff when there is none, then tries again |
| any other `5xx`, a `2xx` whose body is not JSON, no answer in time, a broken connection | tries again after a backoff of its own; `Retry-After` is not read |
| any other `4xx` | steps down as above when it is a refusal; otherwise gives up and reports the fault |
| a `3xx` that was not followed (a redirect from a customer's own endpoint never is) | gives up and reports the fault |

## Goldens

[`golden/`](golden/) are the spec. `node validate.mjs --check` (`gate:schema`) checks them against the
schema, and both sides are tested against the same files: the client in
[`contract.test.ts`](../../../bot/modules/whisper/src/tests/contract.test.ts), the service in
[`test_contract.py`](../../../transcription/tests/test_contract.py). Sealed in
`meetings/shared/checks/seals/contracts.json`.
