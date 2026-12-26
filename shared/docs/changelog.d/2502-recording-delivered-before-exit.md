- **The last minutes of a recording are not lost when storage is slow at the end of a meeting.** The bot now waits,
  after it leaves, for the recording's remaining chunks and its completion signal to reach storage before it ends,
  for up to 90 s (less when it is being stopped by its host). Before, it ended as soon as it had reported the meeting
  over, and chunks still being retried were dropped, which left the recording short and never marked complete. While
  it waits, the meeting's end status and its completed webhook can come up to 90 s later.
- **A screen recording's playlist lists only the parts that reached storage.** A video part that could not be uploaded
  is no longer named in the playlist, so a player does not stop at a part that is not there.
