- **A bot's end report outlasts a short outage of meeting-api.** The final status report was tried five
  times over about 7.5 s; an outage longer than that lost it, and meeting-api's reconcile recorded the
  end itself (`left_alone`, or `stopped` when a stop was asked). It is now tried with a pause that grows
  to 10 s until 30 s, the runtime's default stop grace, are spent; each try is cut at what is left of
  them, but given at least 5 s. An end that meeting-api refuses (409, 422) is not sent again. A bot
  stopped by a termination signal still ends inside that signal's deadline.
