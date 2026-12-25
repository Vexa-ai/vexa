- **A planned meeting's time must be ISO 8601.** `POST /meetings`, `PATCH /meetings/{id}` and
  `PUT /meetings/{platform}/{native_meeting_id}/intent` answer 422 for a time such as
  `2026-12-25 10:00 CET`, which was accepted before and then never joined. A time with an offset is
  stored as the same instant in UTC.
- **A meeting whose bot needs help stays in the meetings list.** `exclude_planned=true` on `GET /bots`
  and `GET /meetings` dropped a meeting while its bot waited for the person's help.
- **`GET /user/calendar` says when the calendar is paused.** Its answer carries `paused`. Saving a new address
  through `PUT /user/calendar` keeps a pause the person set; only `PATCH /user/calendars/{id}` lifts it.
- **The webhook address is stored without the spaces around it**, as it was checked, and is shown back
  and delivered to that way.
- **Invitees given to `POST /meetings` or `PATCH /meetings/{id}` are listed as invited** where meeting
  rooms are on (elsewhere the field is refused with 403, as before). They now show on
  `GET /meetings/{platform}/{native_meeting_id}/participants`, count for the auto-join block list, and one
  address in two spellings is invited once. They are still stored and sent to webhooks as a list of
  addresses.
- **Starting a Vexa call no longer answers 500 once the call is running.** When the call's room cannot be
  labelled with its meeting after a second try, the start answers 201 with `room_named: false` and the
  miss is logged as `call_room_not_named`; a labelled room answers `room_named: true`.
- **A delete set for a meeting's end answers 202 even when the bot cannot be asked to leave now**
  (`VEXA_MEETING_DELETE_LIVE=stop`). Its detail says the bot is being shut down when the leave command
  could not be sent, and that it could not be asked to leave when the platform has no stop, instead of
  saying the bot is leaving.
- **Person-settings refusals list the settings the door accepts**, `guest_prelobby_failure` included and
  `bot_name` left out.
- **Self-hosted: the identity deploy step no longer waits three minutes on a token-hash index that is not
  unique.** It logs once the statements that replace the index, to be run one at a time, and ends as
  soon as no key is left without a hash.
