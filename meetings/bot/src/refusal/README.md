# refusal

One gate between a meeting's captured sound and everything that copies, sends or stores it.

| File | Why it exists |
|---|---|
| `gate.ts` | The gate: a frame is offered once, and everyone who wants sound reads what passed. |
| `person-filter.ts` | What a filter that leaves one person out is given and answers, and what both of them share. |
| `leave-one-out.ts` | Google Meet's filter: which sound goes on while one person is left out. |
| `leave-one-out-tracks.ts` | Zoom's filter: whose track is whose, and so which tracks go on. |
| `frame-time.ts` | How long a frame lasts, for those who need its beginning and its end. |
| `lane-that-forgets.ts` | Replaces the transcription lane at such a refusal, with all it held. |
| `after-refusal.ts` | What else ends when the gate closes: speech not yet transcribed, and the recording. |

Sound enters at three places: `capture/frame-intake.ts` for a meeting page, `wiring/meeting-backend.ts` for a
meeting without one, and `wiring/call.ts` for a call. A further place that takes sound must offer it here too.

**What it does.** It passes everything until somebody in the meeting writes a stop word (`chat_stop_words`). Then it
closes for the rest of the meeting, before the bot leaves:

- no frame reaches the transcription lane or the captured-signal tape;
- speech the lane still holds, or that waits for its turn or a retry, is not sent (`after-refusal.ts` for the lane, and
  the speech client's `maySend` right before each request); an answer still on its way is thrown away, untaped;
- the recording keeps the chunks it had; the one being recorded is dropped whole. A screen recording is ended the same
  way: the part under way and every part not sent yet are thrown away;
- names, captions and speaking times are no longer noted;
- the stop line itself, and any line after it, is not published.

**When the meeting has to be told first** (`chat_notice_first`) the gate starts `waiting`. The capture is attached, so
that a stop word is read before anything is kept, but its sound and captions, when somebody spoke, and the chat are
dropped, and no recording starts. The gate opens when the notice was seen in the meeting's chat. If it was not, or if
the chat reader did not start, the gate closes and the bot leaves. A frame that began before the opening is dropped
whole: the Google Meet page stamps a frame when it is full, 256 ms after it began (`stampedWhenFull`). Who is in the
meeting may be noted while it waits.

**When the chat has to be readable first** (stop words on Teams and Zoom and leave-out words on Zoom, whose chat is in the page only while a panel
is open) the gate starts `waiting` too, and the capture is attached only once the chat can be read; then the gate
opens. If the chat cannot be read within about 30 seconds, or at any later time for as long, the gate closes and the
bot leaves: a line that says no would go unread. On Teams a chat in which nobody wrote may show no list to read; the bot
then posts its notice, when it has one, and looks again for about 10 seconds. `readsChatFirst` in `config/` says when this holds.

**In a call** each participant decides for themselves, on the page they join from, and the others go on (`leaveOut`,
`letBackIn`). That takes a source whose every frame carries the key of the person it is of. `adapters/livekit-room.ts`
ends its subscription to their sound; the gate stops what is on its way; the lane forgets their channels (`forget`): the
sound it holds, the text not confirmed yet and the answers it waits for, with the drafts already shown withdrawn. A
request of theirs that waits for its turn or a retry is not sent (`wanted`). No log names them from then on.

What was already sent before a stop word stays, but for the raw copy: what of it is on the disk is deleted, and so are
the parts of a long meeting that the server has already, at once (`telemetry/part-sender.ts`, `dropTapeUnlessOpen` in
`wiring/telemetry.ts`). The meeting's owner can delete it with the meeting. After a leave-out word
it is erased once the meeting has ended: the bot names the person to the meetings API at that moment
(transcript.v1 `ParticipantRefused`), also when it cannot tell them apart and leaves.

**One person can be left out** where the page shows who is speaking (`chat_leave_out_words`): `refuse(name)`. In doubt
sound is dropped. At the end of the meeting one log line says how many seconds passed and how many were dropped, by
reason and without a name. `refuse` answers false when that person cannot be told apart, and then the gate has to be
closed for all.

- Google Meet moves people between a few channels, so `leave-one-out.ts` judges each frame. It keeps the frame for a
  little over a second and passes it on only when everything points at one other person, from 750 ms before the frame
  began until 750 ms after it ended.
- Zoom gives each speaker a track of their own, but no name with it, and shows one active speaker, late.
  `leave-one-out-tracks.ts` judges the track. It is somebody's once the display turned to that name three times
  (`SURE_ARRIVALS`) shortly after this track alone began to sound (`DISPLAY_LAG_MS`), was still sounding, and no other
  track was speaking whose owner is not sure. A turn to another name starts the count again, and so does a turn to this
  name while the track is silent. Until then, and for as long as nobody else can be ruled out, the track is dropped. Frames are kept
  for 3.5 s (`HOLD_MS`). What goes on carries the name of the track's owner, never the one the page put on it. The filter
  listens and counts from the start of the meeting, also while the gate waits, so that a track may be known already when
  somebody refuses.

There is no way back in: a chat line proves a name, not a person. A recording and a tape
hold everybody, so neither runs beside this.

**What leaving one person out does not do.** It rests on what the page shows, so a wrong or missing light is a wrong
decision. A page too busy to run its scans on time also stamps its frames late, by at most the 600 ms a gap between scans may
have. A bot sent again to the meeting does not know who refused. Finished text from before the refusal that still waits for
the transcript store is delivered, and erased with the rest after the meeting. The lane's log lines name speakers, also the one it stops for at a refusal.

**Zoom's filter has not been measured in a live meeting.** Its numbers are assumptions: `SURE_ARRIVALS`, `DISPLAY_LAG_MS`,
`HOLD_MS`, `AT_ARRIVAL_MS` and `NOISE_BESIDE`. So a server has to switch it on
(`VEXA_ZOOM_LEAVE_OUT` in meeting-api). At the end the bot logs what a measurement needs, without a name, also when nobody
refused: `[bot] whose track is whose: arrivals=… on_one_track=… contrary=… tracks=… sure=… sure_after=…`. `arrivals` are
the turns of the display to a name, `on_one_track` those that spoke for one track, `contrary` those of them against the
name the track had, `sure` the tracks that had one name often enough, and `sure_after` the seconds from the first sound
of each to that moment. A display that is slower than assumed, or that turns to the wrong name three times running, gives
a track the wrong owner. So does a right display, when three times running somebody speaks on over others and falls
silent just as it turns to them, while another person says a word. A room device or a phone line is one track, whoever speaks there.
An unknown track much quieter than the one that refused (`NOISE_BESIDE`, 20 dB) counts as noise, so somebody that
quiet does not hold up the decision whose track is whose, and in a test about 7 s of such a mistake went through.

**What it does not do.** On every other meeting page one refusal ends the capture for all. The bot reads the chat a moment
after a line is written. A voice note has capture of its own and does not pass through the gate.

**What a consumer owes.** Read frames only from `onPass` and never change their samples. On `onRefusal`, drop at once
whatever is still in memory for those `isOut` names; do not send it to finish a sentence.
