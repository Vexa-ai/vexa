- **Brain: a connection call the person's Grant leaves out says so.** When a person's connection is set up but its
  Grant does not allow the call, and connecting again would not change that, the connections door now answers 403 with
  the reason `not_covered: this connection does not allow <call>` instead of 409 "connect first". A reader of another
  person's record is told only "connect first" or "the connection refused".
- **Brain: sign-in no longer widens what an automation may do with a person's account.** A sign-in only narrows an
  existing Grant to the calls its declaration names; a wider list takes effect at the person's next consent to that
  account.
- **Brain: answers at the sign-in link's path are not cached.** Every answer at `/api/auth/link` carries
  `Cache-Control: no-store`.
- **Brain: automations under database load.** An event or a scheduled listing that the database keeps refusing for now
  is retried for a bounded time and then filed as a refused run ("core refused") on the automation, instead of being
  retried with no end. What the agent's model is told when an answer is withheld or a call is refused now says the
  actual reason.
