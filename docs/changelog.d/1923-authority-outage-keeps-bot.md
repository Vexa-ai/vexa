- **Optional: a billing outage no longer ends a running meeting (#1923).** With a service authority
  configured, set `continuation_on_unavailable: "continue"` to keep bots in their meetings while it
  cannot be reached (no connection, a timeout or a 5xx). Each minute is remembered and asked about once it answers, so it may be charged
  afterwards. The default stays `"stop"`, and new bots are still refused during an outage. See
  [Configuration](/configuration).
