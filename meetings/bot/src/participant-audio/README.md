# participant-audio

Sends each participant's live sound to the address the account's owner saved, as
[`participant-audio.v1`](../../../shared/contracts/participant-audio.v1/README.md) states. Off unless the launch carries
`participantAudio`.

It captures nothing itself: it reads the same frames as the transcript, from the [refusal gate](../refusal/README.md).
It runs on Google Meet. Zoom's sound comes apart too, but is switched off (`OFF` in `index.ts`) until somebody there can refuse
through the bot. Elsewhere the bot hears one mix, and no part of a mix is one person's sound. A meeting
joined through a worker's own backend rather than the page has no feed.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door: makes the feed, or nothing when the launch does not ask for it. |
| `streams.ts` | Which stream a frame belongs to: a track on Zoom, a displayed name on Google Meet, else unattributed. |
| `told.ts` | Whether the people in the meeting were told and can refuse: no sound goes out before that, or while the bot cannot read the chat. |
| `sender.ts` | The connection: the address check, both proofs, order, the 5 seconds kept, gaps, reconnecting. |
| `wire.ts` | The bytes of a sound frame, the signature, the proof. |
| `messages.ts` | The types of the messages. |

**A slow or lost receiver** costs the caller nothing: a frame is placed in a bounded queue and the call returns.
**A refusal** at the gate empties that queue and ends the streams of whoever is out. If the socket already holds unsent bytes, the connection is ended with them.
Where one person is left out, the gate hands over only the others' frames, late and under the name the page showed, so
nothing here has to judge a frame. Every unattributed stream ends at that refusal too, as it may have carried them.
**Before the notice is in the chat**, and whenever the bot cannot read the chat, frames are dropped here, whatever `chatNoticeFirst`
says. What waits in the queue at that moment is dropped too, no name is sent, and the receiver is told why (`sound_state`). The transcript goes on.
**The address** is checked by the outbound URL guard before each connection and again by the lookup the socket uses;
redirects are not followed. Neither the address nor the secret is logged.
