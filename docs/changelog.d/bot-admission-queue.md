- **Bot admission queue in meeting-api.** With admission `on` and `queue` `on` in the account's
  `bot_limits`, a `POST /bots` for a new meeting over the account's ceiling is answered `202` with the
  meeting in status `queued` instead of `429`. Its `data.admission_queue` gives `queued_at`, `deadline`,
  the request's `position` in its account's queue and `expected_admit_at` (from the account's admit
  rate over the last 15 minutes; null with no admits). A sweep admits each account's queued requests
  in order as seats free, taking accounts in turn; a request still queued after
  `VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S` (default 900) fails with a reason naming the wait. A stop
  cancels a queued request. The system webhook targets receive `meeting.status_change` to `queued`.
  `/metrics` adds `vexa_bot_admission_queue_depth` and `vexa_bot_admission_queue_wait_seconds`, both
  absent until the queue is used. With the queue off, over the ceiling is `429` as before.
  A start the service authority refuses with `concurrency_limit_reached` is queued the same way, and a
  queued start it refuses again for that reason stays queued until its max wait; any other refusal by
  the service authority is answered `403` (or fails a queued request) as before. An account with no
  cap is never over a ceiling, so its starts are never queued.
  `VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT` (unset: no limit) caps how many requests one account
  may have queued; past it the answer is `429`. When a queued request is admitted, the account's cap
  is read again from identity, and the requester must still be able to write to the meeting's
  workspace; if identity cannot answer, the request stays queued. A worker's delegated request is
  never queued. The stored start, including the passcode, is cleared in the same write that ends
  the request. The api.v1 contract declares the `202` answer, the `queued` status and
  `AdmissionQueueEntry`. A queued request records the id of the API key that made it (never the key)
  and fails at admit if that key was revoked or has expired; a request with no key id is not
  queued. The bot account is resolved again at admit from the caller's choice, with the same rules
  as `POST /bots`. A queued request fails with a fixed `failure_reason`.
- **identity: the API key id.** `/internal/validate` answers `key_id`, the API key's row id, for an
  API key or a session (identity.v1); the gateway signs it on as `key_id` and forwards
  `x-user-key-id` (gateway-identity.v1). admin-api adds the internal, read-only
  `GET /internal/users/{user_id}/api-keys/{key_id}`, which answers `{"active": boolean}`.
- **The booking stamp stays internal.** `data.booking` is no longer sent in webhooks or served on
  meeting reads.
