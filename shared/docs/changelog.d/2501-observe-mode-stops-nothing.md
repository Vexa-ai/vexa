- **A service authority in observe mode no longer stops a running bot.** When the authority answered badly, or
  was down with `continuation_on_unavailable: "stop"`, the undecided minute ended the bot mid-meeting; the minute
  is now booked as debt and asked about again, and the bot stays.
