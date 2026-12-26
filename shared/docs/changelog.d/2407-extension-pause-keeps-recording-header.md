- **Browser extension: a recording paused from its start still plays.** When Pause was pressed before the first
  recording chunk was sent, that chunk was dropped with the sound, and with it the WebM header every later chunk needs,
  so the whole recording would not play. While paused, the extension now keeps that chunk's header alone, with no sound,
  and sends it before the first chunk after Resume; a recording paused until Stop sends nothing.
