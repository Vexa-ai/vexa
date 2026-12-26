# ADR 0051 — An uploaded recording is transcribed by meeting-api

**Status:** proposed · 2026-12-15 · issue [#1694](https://github.com/Vexa-ai/vexa/issues/1694)

## Context

Until now a transcript reached Vexa two ways: a bot transcribed its meeting live, or a person
imported words someone else had already written (`POST /meetings/{id}/transcript-import`,
`POST /meetings/import`). Nothing transcribed after the fact: transcription was a live-pipeline
concern.

A recording made where no bot could be (a phone call, a meeting in a room) is audio with no
transcript. The bot's voice-note lane (#1783) also takes audio without a meeting, but its speaker
streams run on the wall clock: audio fed faster than it was spoken is dropped once a request is
outstanding (`gmeet-pipeline/src/speaker-streams/manager.ts`, the held-audio bound). An hour-long file
would have to be paced in for most of an hour, holding a bot container, through a new bot platform
across `invocation.v1`, the bot and `bot_spawn`.

## Decision

`POST /meetings/upload` (module `meeting_api/upload`) transcribes the file in meeting-api:

- ffmpeg, already in the image, decodes it to 16 kHz mono, reading only audio containers;
- the file goes to the STT backend in 30-second windows at the `deferred` tier, so live meetings
  keep their place on a shared backend; only a deployment-owned backend is called (a person's own
  endpoint refuses the upload with `409`), and a deployment with a service authority refuses it;
- the segments land through the collector's import write (`complete_transcript_import`), the same
  write the bundle import uses, so the meeting is completed with its transcript in one transaction.

The bot's always-on low-confidence rule is applied to the segments; its streaming confirmation is
not, because a file is transcribed once, not drafted.

## Consequences

- meeting-api now calls the STT service with audio (CALM edge `ma-stt-upload`), behind the
  `meeting_upload` feature switch.
- The job lives in the process that accepted the upload. A restart loses it; the row's deadline and
  the `upload-deadline` sweep end it `failed` (`upload: interrupted`) rather than leaving it waiting.
- Uploads fire no webhook and no post-meeting flow: those hang off the bot lifecycle, which an
  upload does not run.
- A meeting a bot recorded but nothing transcribed is a separate route,
  `POST /meetings/{meeting_id}/transcribe` (module `meeting_api/transcribe`), under the same refusals.
