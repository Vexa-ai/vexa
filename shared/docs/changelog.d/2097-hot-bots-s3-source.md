- **Hot bots can read their rollout from an S3 bucket (#2097).** meeting-api now comes with a source for it:
  `VEXA_BOT_HOT_SOURCE=vexa_meeting_api.bots.hot.s3_source:S3Source`, with `BOT_HOT_BUCKET` and a read-only
  `BOT_HOT_S3_ACCESS_KEY` / `BOT_HOT_S3_SECRET_KEY`. Off unless named; named without them, meeting-api does not start. See
  [Configuration](/configuration#hot-bots).
