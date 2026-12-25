- **A bot whose command subscription fails tries it again.** A refused subscription to the meeting's
  command channel is retried with a growing pause (up to 10 s) until it holds or the bot ends, so a
  later stop, speak or chat command still reaches the bot. The log says that commands are not heard at
  the first three failures and then about once a minute, and logs the recovery.
