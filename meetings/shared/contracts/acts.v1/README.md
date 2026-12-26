# acts.v1 — the bot command bus

Control-plane → bot, over redis pub/sub on **`bot_commands:meeting:{meeting_id}`**. One JSON message per
command, discriminated by `action`; **unknown actions are ignored** (forward-compatible).

## Commands
- **Core control** (always honored): `leave` · `reconfigure` (language/task/allowedLanguages).
  meeting-api's `leave` carries the `meeting_id` its channel already names; a bot leaves with or without it.
- **Voice agent** (optional, gated by `voiceAgentEnabled` in the invocation): `speak` · `speak_audio` ·
  `speak_stop` · `chat_read` · `screen_show` · `screen_stop` · `avatar_set` · `avatar_reset`.
  The optional `id` of `speak` and `speak_audio` names the utterance: `POST /bots/{platform}/{native_meeting_id}/speak` sets it
  to the `request_id` it answers with, and every bot log line about that utterance carries it.
- **Chat** (ungated, a text act): `chat_send` types `text` into the meeting chat. Its optional `id`
  names the send; the bot then reports the outcome as a transcript.v1 `ChatSendResult` on its signed
  `transcription_segments` stream (`posted`, or not with the `ChatSendFailure` reason), which is how
  `GET /bots/{platform}/{native_meeting_id}/chat/{request_id}` learns whether the line posted.

## A command the bot cannot carry out
It is answered on the bot's signed `transcription_segments` stream with a transcript.v1 `ActResult`:
the command's name and `not_supported`. The answer is final; sending the command again changes nothing.
- No bot carries out `chat_read`, `screen_show`, `screen_stop`, `avatar_set` or `avatar_reset`.
- `speak` and `speak_audio` are answered so where the bot has no voice (a voice note, a Vexa call, a backend without a page),
  `reconfigure` for a voice note and a Vexa call, and `chat_send` on every platform but Google Meet,
  Jitsi, Teams and Zoom. A `chat_send` with an `id` gets its `ChatSendResult` (`unsupported_platform`) and no second answer.

`Act` is the `oneOf` of all variants (`$defs`). No auth token (transport-layer), no tenancy fields.
Goldens (`Act.<case>.json`) validate against `#/$defs/Act` via `gate:schema`.
