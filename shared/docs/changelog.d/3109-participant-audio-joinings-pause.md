- **Live participant sound pauses for everybody when somebody joins.** A participant who joins later may not
  have seen the notice, so the bot stops sending everybody's sound until a new notice stands in the chat
  (`sound_state` with `reason: "somebody_joined"`), and also while it cannot see whether somebody joins
  (`joinings_unseen`). Both reasons are new values of `participant-audio.v1`, and an older copy of its schema refuses
  them: update your copy, and do not refuse a `sound_state` for a `reason` you do not know; treat it as sound off.
