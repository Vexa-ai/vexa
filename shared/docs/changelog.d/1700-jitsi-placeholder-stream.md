- **A bot alone in a Jitsi room leaves when it should.** Jitsi keeps a silent placeholder audio stream in
  every call. The bot counted it as a participant whose audio never arrived, so it stayed in an empty
  room and logged a capture that was not there.
