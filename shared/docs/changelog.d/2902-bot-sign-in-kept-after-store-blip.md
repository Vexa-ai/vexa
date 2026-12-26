- **A new sign-in of a bot account is not overwritten by an older bot.** When the store failed between
  saving a signed-in profile and its listing, a bot started from the previous sign-in could still write
  its cookies over the new ones, and the account had to be signed in again. Such a write-back is now
  refused.
