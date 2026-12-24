# recording

What the bot records, and the two sessions that are about sound rather than a meeting page.

| File | Why it exists |
|---|---|
| `chunk-sink.ts` | The meeting recording: each chunk the page produces is uploaded the moment it exists. |
| `video-recording.ts` | The meeting as the bot's display shows it, with its sound, when the deployment asks for video. |
| `voice-note.ts` | A voice note: no meeting to join; the bot reads the person's audio from a stream and transcribes it. |
| `speak-controller.ts` | The queue of things to say: `speak` adds to it, `speak_stop` empties it. |
| `tts-playback.ts` | Synthesized speech played into the bot's virtual microphone. |
