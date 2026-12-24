- **A planned meeting's time must be ISO 8601.** `POST /meetings`, `PATCH /meetings/{id}` and
  `PUT /meetings/{platform}/{native_meeting_id}/intent` answer 422 for a time such as
  `2026-12-25 10:00 CET`, which was accepted before and then never joined. A time with an offset is
  stored as the same instant in UTC.
- **A meeting whose bot needs help stays in the meetings list.** `exclude_planned=true` on `GET /bots`
  and `GET /meetings` dropped a meeting while its bot waited for the person's help.
- **Saving a calendar address through `PUT /user/calendar` connects a paused calendar.** Before, the
  answer said the address was set while the calendar stayed paused and none of its meetings was joined.
- **The webhook address is stored without the spaces around it**, as it was checked, and is shown back
  and delivered to that way.
