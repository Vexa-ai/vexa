# @vexa/transcribe-whisper

**One idea:** a window of audio goes in, Whisper's segments come out, and everything that can go wrong on the way has one name.

This is the only place the bot talks to the speech-to-text service (an OpenAI-compatible `POST /v1/audio/transcriptions`, the [`transcription.v1`](../../../shared/contracts/transcription.v1) contract). It encodes the audio, waits its turn at the bot's shared gate, sends, retries what is worth retrying, and drops the segments Whisper invented before anyone downstream sees them. It knows nothing about speakers, meetings or confirmation.

```
transcribe(audio, language?, prompt?)
   │ audio-body   Float32 → FLAC (or WAV if the service refuses FLAC)
   │ stt-gate     wait for a slot; all requests pause together while the service is overloaded
   │ request      multipart form → POST, through the URL guard when the endpoint is a customer's
   │ faults       any failure → TranscriptionError with a kind
   │ answer       JSON → segments, minus low-confidence ones and ones placed over silence
   ▼
TranscriptionResult
```

## Files

```
whisper/
  README.md                    this page
  package.json                 name, build and test scripts
  tsconfig.json
  src/
    index.ts                   the front door: everything a caller may import
    transcription-client.ts    the client: one transcribe call, its attempts, and what each failure leads to
    config.ts                  the client's settings with their defaults
    stt-v1.ts                  the shapes of the answer: word, segment, result
    faults.ts                  the failure vocabulary: every HTTP status and network error as one typed error
    timeout.ts                 how long one request may take, sized to its audio and its upload
    audio-body.ts              the audio as an upload body: FLAC or WAV
    flac.ts                    a small lossless FLAC encoder, no dependency
    request.ts                 one HTTP attempt: the multipart form, the POST, the deadline
    post-audio.ts              the POST itself, repeated where a redirect inside the service asks for it
    answer.ts                  the service's JSON as a result, with invented segments removed
    confidence.ts              the rule for a segment Whisper itself was unsure of
    voice.ts                   how much of a stretch of audio holds a voice
    stt-gate.ts                one per bot: a bound on requests in flight, a shared pause on overload, a breaker
    url-guard.ts               may this process send a request to a URL somebody else chose
    outbound-url-vectors.json  the guard's test table, shared byte for byte with the Python guard
    log.ts                     the logger the host injects
    tests/                     one per rule, and the contract's examples
```

## Reading order

1. `transcription-client.ts`: the attempt loop is the module.
2. `faults.ts`: what the loop branches on.
3. `request.ts`, then `answer.ts`: one attempt out, one answer in.
4. `stt-gate.ts`: what happens to everyone when the service says it is overloaded.
5. The leaves as needed: `timeout.ts`, `audio-body.ts`, `confidence.ts`, `url-guard.ts`.

## Dependencies

`transcription-client.ts` → `request.ts`, `answer.ts`, `stt-gate.ts`, `audio-body.ts`, `timeout.ts`, `faults.ts`, `config.ts`.
`request.ts` → `post-audio.ts`, `url-guard.ts`, `stt-gate.ts`, `faults.ts`, `config.ts`. `answer.ts` → `confidence.ts`, `voice.ts`, `stt-v1.ts`. `audio-body.ts` → `flac.ts`. `faults.ts` → `stt-gate.ts` (one predicate: does a 5xx body relay an overload).
`stt-v1.ts`, `confidence.ts`, `voice.ts`, `flac.ts`, `post-audio.ts`, `stt-gate.ts`, `url-guard.ts` import no other file here but `log.ts`. Node builtins only.

## Verify

```bash
pnpm --filter @vexa/transcribe-whisper build
pnpm --filter @vexa/transcribe-whisper test
```
