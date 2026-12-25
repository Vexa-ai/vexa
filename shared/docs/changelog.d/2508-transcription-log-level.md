- **`LOG_LEVEL` sets how much the transcription service itself logs.** It reached only the web server, so
  `LOG_LEVEL=debug` showed none of the service's own debug lines, and an empty `LOG_LEVEL` was passed on as an empty
  level. It now applies to both, in any case, and empty means `info`. `trace` gives the service's own debug lines.
  A word other than `critical`, `error`, `warning`, `info`, `debug` or `trace` now stops the start and is named.
