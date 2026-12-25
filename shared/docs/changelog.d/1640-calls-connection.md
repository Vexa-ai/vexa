- **Calls: joining holds up when the connection or the room does not.** A connection that does not open is tried once
  more, in a room of its own. A full call answers `409 call_full` ("This call is full. Try again when someone has left.")
  when the token is asked for, instead of a connection that closes; the hidden listener takes no place, and a person who
  comes back takes their own place again. When the people in a call cannot be counted, the join goes on and the media
  server still holds the limit. A room that is gone reads as an ended call, and a bad call setting
  (`CALL_MAX_PARTICIPANTS`) is named in a `503`. **Join again** keeps the choices made before joining and in the call,
  and can be tried again when it fails.
