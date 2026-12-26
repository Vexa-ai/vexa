- **A bot whose end the sweep finds keeps the time the runtime saw it stopped.** When the runtime gives a
  stop time for a lost bot's workload, the meeting's last `status_transition` holds that time with
  `timestamp_source: runtime` instead of the time the sweep handled it. It is when the runtime found the
  stop: after a runtime restart, the time it looked again. The bundle's `left_at` follows it; the
  meeting's `end_time` stays the time the end was recorded. Service provenance does not read this time.
