- **A Discord call that turns end-to-end encrypted after the bot joined keeps being transcribed.** The bot set up the
  keys of each speaker only when the call was encrypted from its start; in a call that switched later, the speakers'
  keys were never set, so their encrypted sound could not be read.
