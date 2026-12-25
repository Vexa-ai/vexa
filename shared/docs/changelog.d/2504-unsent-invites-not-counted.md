- **Invite emails that certainly did not reach the mail service no longer count against the 30 per
  hour.** When the mail service is not set up, refuses the request or cannot be reached, the address's
  `notified` value is `false` and the owner's hourly count is left as it was. A request that got no answer
  in time still counts, since the email may have gone out.
