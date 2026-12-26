- **An onboarding event that does not reach the flows service is logged as a warning.** A publish
  that fails, or that the flows service answers with an error status, now writes one WARNING line
  with the event type and its id, where before it was a DEBUG line or nothing.
