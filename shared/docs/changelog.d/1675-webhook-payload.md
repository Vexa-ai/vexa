- **Webhook bodies no longer carry share-link hashes, readers or raw calendar events (#1675).** A delivered
  `meeting.data` could hold `share_grants`, `transcript_viewers`, `auth_userdata_path` and the whole calendar
  event with every attendee's address. They are left out. The `metadata` you set, whatever its keys are called,
  and a recording's `storage_path` come as before. See [Webhooks](/webhooks#payload).
