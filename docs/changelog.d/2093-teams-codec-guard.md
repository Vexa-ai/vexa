- **Teams bots no longer record silence when Teams switches a call to its own audio codec (#2084).**
  Since early December some Teams calls ask the browser to use Microsoft's SATIN/MUCH codecs, which
  the bot cannot hear: it was admitted and saw who spoke, but recorded silence. The bot now keeps
  every Teams call on Opus, and its log names the inbound audio codec (`[TeamsCodec] inbound
  audio/opus … — decoding`), with a warning when a call still arrives as `audio/L16` with no
  decoded audio.
  Root cause and workaround reported by @tobymarks, building on attendee-labs/attendee#1208.
