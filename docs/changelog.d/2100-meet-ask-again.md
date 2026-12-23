- **Google Meet: the bot can ask to join again when Meet ends an unanswered request.** Meet ends a
  request nobody answers after about 10 minutes. With the join policy's `google_meet.maxRequests`
  above 1, the bot asks again while `max_wait_for_admission` lasts. Off by default (`1`).
