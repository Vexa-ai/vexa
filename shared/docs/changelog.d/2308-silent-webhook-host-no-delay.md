- **One webhook receiver that does not answer no longer delays everyone else's retries.** Each of its queued
  deliveries waited for its own timeout before the next customer's retry was sent. After one timeout or refused
  connection, that receiver's other deliveries wait for the next pass, unsent and with no attempt counted;
  another receiver on the same host is still sent to.
