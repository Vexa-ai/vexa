- **One bad character no longer holds back a transcript.** A line with half of an emoji, or with a zero byte, could not be written
  to the database, and every later line of that meeting waited behind it. So did a name longer than 255 characters. The character
  is replaced now, the name is cut, and the line is stored. Leaving a person out or erasing them goes by the name as it is stored.
- **A failed write is logged by the kind of fault only.** PostgreSQL and its driver can quote the row they refused, so for
  a transcript's lines and a meeting's status, also in the sweeps that end a meeting, the meetings API logs the type of the error and its code, never its message. A bot on Google
  Meet no longer logs the text of the page element that told it the call had ended.
