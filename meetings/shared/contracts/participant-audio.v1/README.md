# participant-audio.v1 — the live sound of each participant, sent to the customer

The bot's outbound WebSocket: which messages and sound frames it sends to the address a person saved, and how each
side proves itself. Off unless a bot is requested with `participant_audio: true`; Google Meet only.

> **SEALED** — `participant-audio.schema.json` is pinned in `meetings/shared/checks/seals/contracts.json`; a change rides
> the human contract review (`pnpm seal:contracts` re-pins the hash).

## Connecting

The bot opens the saved `wss://` address with these headers. No key is ever in the address.

| Header | Value |
|---|---|
| `X-Vexa-Timestamp` | seconds since 1970 |
| `X-Vexa-Challenge` | 32 random bytes, hex, new for each connection |
| `X-Vexa-Signature` | `sha256=` + HMAC-SHA256(secret, `<timestamp>.participant-audio.v1.<challenge>`), hex |

The receiver checks the signature and refuses an old timestamp. Its **first message**, within 10 seconds, proves that it
holds the secret too:

```json
{"type": "accept", "proof": "sha256=<HMAC-SHA256(secret, \"accept.<challenge>\"), hex>"}
```

Until the proof is right the bot sends nothing: no sound, no name, no meeting id. After three connections without a right
proof the bot stops trying for that meeting. Later messages from the receiver are ignored.

## Messages from the bot (text frames)

| `type` | Meaning |
|---|---|
| `hello` | first after the proof: the meeting and the sound format |
| `sound_state` | whether sound goes out at all, and if not, why ([below](#when-no-sound-goes-out)): after each `hello`, and whenever it changes |
| `stream_opened` | a stream begins, or is stated again after a reconnect and when sound goes on again; the same `stream` number is the same stream. While sound is off no stream is stated. Once it is on, a stream that was not stated again after a reconnect has ended |
| `stream_named` | a stream got its name, or a corrected one. Not sent for Google Meet, where a stream with a participant has its name from the start |
| `stream_closed` | no more sound comes on this stream: somebody asked not to be sent (`participant_refused`), or the bot lost its permission (`permission_withdrawn`). It says when and which stream, never who. When sound was still on its way, the bot cuts the connection instead of sending this |
| `gap` | sound that was captured and not delivered |
| `bye` | the meeting is over for the bot; the connection closes |

`attribution` says what a stream is:
- `person` — one participant, as well as the platform lets the bot tell.
- `unattributed` — one track whose speaker is not known at that moment. It has no participant and no name, and may carry
  different people over time.

`name_source` says where a name comes from:
- `inferred` — the bot concluded it. Always so where the bot joins as a browser: no web page says whose
  sound a track is.
- `platform` — the platform itself says whose sound it is. No source that sends sound today does.

`participant_id` is steady for one bot in one meeting and means nothing outside it. On Google Meet
tracks change speakers, so it follows the displayed name: two people with one name share it.

## Sound (binary frames)

| Bytes | Field |
|---|---|
| 0 | version: 1 |
| 1 | kind: 1 = sound |
| 2–3 | stream number, unsigned, big-endian |
| 4–7 | sequence number within the stream, unsigned, big-endian; a jump means frames were lost |
| 8–15 | capture time of the first sample, milliseconds since 1970, unsigned, big-endian |
| 16– | samples: 16-bit signed little-endian, 16 kHz, mono |

Accept any frame length. Silence is not sent: place sound by its time, not by counting frames.

## When no sound goes out

People in the meeting can refuse only when they were told how, and when the bot reads what they write. So no sound of anybody,
and no name, leaves before the notice stands in the meeting's chat, and none while the bot cannot read the chat. Somebody who joins later
may not see the notice, so from then on **everybody's** sound pauses until a new notice stands in the chat. No field of a request
changes this. `sound_state` with `on: false` begins a pause and the next one with `on: true` ends it, each with its time in `at_ms`: what
lies between is not silence, but sound that was not sent. `reason` says why:

| `reason` | Meaning |
|---|---|
| `notice_pending` | the notice is not in the chat yet |
| `notice_not_posted` | the notice could not be posted, at the start or for somebody who joined, there after three tries: no more sound comes in this meeting |
| `somebody_joined` | somebody joined, or may have joined while the bot could not see it; the sound goes on once a new notice stands in the chat |
| `joinings_unseen` | the bot cannot see whether somebody joins. When it can again, `somebody_joined` follows |
| `chat_unreadable` | the bot cannot read the chat, for example because the host switched it off. It looks about every two seconds, drops what still waits, and goes on when it can read again, after it has read what was written meanwhile |
| `participant_refused`, `permission_withdrawn` | the sound ended for everybody |

`reason` may gain values within v1, and the schema lists only the values of its own date. A receiver does not refuse a
`sound_state` for its `reason`: one it does not know means sound off, as `on: false` already says.

Sound captured while it is off is never sent later, and no `gap` counts it: `sound_state` says from when to when. When sound goes on
again, the bot states the open streams right after `sound_state`.

## A slow or lost receiver

The bot keeps at most 5 seconds of sound for the receiver, then drops the oldest and says so in a `gap`. It reconnects after
1, 2, 4 … 30 seconds until the meeting ends. Every 30 seconds it sends a WebSocket ping; when the last one has no answer by
then, it takes the connection for lost and connects again. Neither the meeting nor the transcript waits for the receiver.

## Conformance

Goldens in [`golden/`](golden/) are named `<Shape>.<case>.json`; `validate.mjs` checks each against its `$def` and recomputes
the signature, the proof and the sound frame of `Vector.connection.json`. The bot's tests are held to the same file.
