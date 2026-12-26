- **A meeting's end is not lost when the database is briefly away.** When the API could not reach the database
  to store a bot's status, it still answered that the status was taken, and the bot's repeat changed nothing, so
  the meeting stayed active until a sweep ended it as failed. The API now answers 503 and the bot sends the status
  again; the repeat is stored when the database is back within the bot's retries (about 7.5 seconds for an end).
