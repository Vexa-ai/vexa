# participant-audio

Sends each participant's live sound to the address the account's owner saved, as
[`participant-audio.v1`](../../../shared/contracts/participant-audio.v1/README.md) states. Off unless the launch carries
`participantAudio`.

It captures nothing itself: it reads the same frames as the transcript, from the [refusal gate](../refusal/README.md).
It runs on Google Meet. Zoom's sound comes apart too, but is switched off (`OFF` in `index.ts`) until somebody there can refuse
through the bot and its page tells who joins. Elsewhere the bot hears one mix, and no part of a mix is one person's sound. A meeting
joined through a worker's own backend rather than the page has no feed.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door: makes the feed, or nothing when the launch does not ask for it. |
| `streams.ts` | Which stream a frame belongs to: a track on Zoom, a displayed name on Google Meet, else unattributed. |
| `told.ts` | Whether the people in the meeting were told and can refuse: no sound goes out before that, or while the bot cannot read the chat. |
| `joinings.ts` | Somebody who joins later: all sound pauses until a new notice stands in the chat. |
| `sender.ts` | The connection: the address check, both proofs, order, the 5 seconds kept, gaps, reconnecting. |
| `wire.ts` | The bytes of a sound frame, the signature, the proof. |
| `messages.ts` | The types of the messages. |

**A slow or lost receiver** costs the caller nothing: a frame is placed in a bounded queue and the call returns.
**A refusal** at the gate empties that queue and ends the streams of whoever is out. If the socket already holds unsent bytes, the connection is ended with them.
Where one person is left out, the gate hands over only the others' frames, late and under the name the page showed, so
nothing here has to judge a frame. Every unattributed stream ends at that refusal too, as it may have carried them.
**Before the notice is in the chat**, and whenever the bot cannot read the chat, frames are dropped here, whatever `chatNoticeFirst`
says. What waits in the queue at that moment is dropped too, no name is sent, and the receiver is told why (`sound_state`). The transcript goes on.
**When somebody joins**, frames are dropped until the notice was posted again and stands in the chat. This holds for everybody's sound, because
whose sound a track carries is only guessed. The page tells a joining by its head count, by a new tile and by its spoken announcement, a quarter of a
second apart (`gmeet-capture/src/people.ts`); a head count that cannot be read for two seconds pauses the sound too. The notice goes out 8 seconds
after the last joining. Within a minute of such a notice, the next one waits until the minute is over and nobody came for 10 seconds, so that a crowd gets
at most one a minute and not one each. While people keep coming faster than that, the sound stays off. What already waits for a slow receiver was said before
the joining and is still sent; when the connection was lost meanwhile, it is given up and told as a gap. Three notices in a row that do not show in the chat end the sound for the meeting.
**The address** is checked by the outbound URL guard before each connection and again by the lookup the socket uses;
redirects are not followed. Neither the address nor the secret is logged.
