- **The raw copy of a long meeting can be kept whole.** With `VEXA_CAPTURE_SIGNAL_PART_BYTES` a bot sends the sound of its copy in
  numbered parts while the meeting goes on, so the size limit no longer ends the copy, and a bot that had no stop words leaves what it had
  sent when it dies. The copy says how many parts there are and which are missing. It is off until you set it, and meeting-api has to be on
  this version first. See [A long meeting in parts](/configuration#a-long-meeting-in-parts).
- **A stop word also deletes the parts of a raw copy that were already sent**, at once, and a part that arrives late is refused.
  A stop word that comes while the bot sends the copy at the end of the meeting deletes what had arrived, with parts or without, if the bot can reach the service then. If it cannot, the arrived part of a copy
  sent whole stays until its age, the size budget or you delete it.
  Parts whose bot never said that the meeting ended without a no are deleted a day after the last one.
- **A copy is not deleted when the storage does not answer whether it is marked to be kept.** Marking a copy that was deleted at
  the same moment now answers `404`.
