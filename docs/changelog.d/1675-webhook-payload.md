- **Webhook bodies no longer carry share-link hashes or readers' emails (#1675).** A delivered
  `meeting.data` could hold `share_grants`, `transcript_viewers`, `auth_userdata_path` and keys named like a
  credential. They are left out, as they already were from an API answer to anyone but the owner. See
  [Webhooks](/webhooks#payload).
