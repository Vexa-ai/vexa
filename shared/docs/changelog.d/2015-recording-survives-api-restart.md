- **Recordings no longer lose audio while meeting-api restarts.** The bot gave each piece of a recording
  three tries in 1.5 seconds, so a restart left a silent hole. It now keeps trying a piece for up to two
  minutes while the server cannot be reached or answers with a server error, and sends the next ones after
  it, in order. A request the server refuses is still given up after three tries.
