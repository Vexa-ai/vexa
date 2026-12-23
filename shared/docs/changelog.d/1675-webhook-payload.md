- **Webhook bodies no longer carry share-link hashes, readers or raw calendar events (#1675).** A delivered
  `meeting.data` could hold `share_grants`, `transcript_viewers`, `auth_userdata_path` and the raw calendar
  event, an unfiltered copy of the calendar service's object. They are left out. The `metadata` you set, whatever
  its keys are called, a recording's `storage_path`, a calendar source's `uid` and the meeting's `attendees`, with
  their email addresses, come as before. See [Webhooks](/webhooks#payload).
