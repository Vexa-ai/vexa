- **Raw copies can be kept for a number of days whatever their size, and a faulty call's copy longer.** `SIGNAL_TAPE_KEEP_DAYS`
  stops the size budget from deleting a raw copy before that many days. `SIGNAL_TAPE_FAULT_DAYS` marks the copy of a call that
  ended with a fault to be kept that long, and an instance admin marks one with
  `PUT /meetings/{meeting_id}/signal-tapes/{session_uid}/mark`: a reason and an end. Both settings are off until you set them. See
  [Keep one longer](/how-to/read-log#keep-one-longer).
