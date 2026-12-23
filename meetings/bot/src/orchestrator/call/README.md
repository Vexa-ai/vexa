# orchestrator/call

A Vexa call: the bot is a hidden listener in a LiveKit room, with no page and no admission, and every
participant's audio track is its own transcript channel.

| File | Why it exists |
|---|---|
| `room.ts` | The room as a port. The real one is `../../adapters/livekit-room.ts`. |
| `audio.ts` | A room's audio frame as the transcription lane takes it: mono, 16 kHz. |
| `source.ts` | One channel per participant, and when the call has ended. |
| `session.ts` | The call as the orchestrator sees it: join, pipeline, time cap. |
| `index.ts` | The door. |
