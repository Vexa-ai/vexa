- **Calendars with years of history sync (#1182).** A provider's secret iCal address exports the whole
  calendar, and feeds over 2 MB were refused with no way round it. The limit is now 10 MB and a setting:
  `CALENDAR_MAX_ICS_BYTES` (`calendar.maxIcsBytes` in Helm). A large web page pasted instead of a feed is
  named as a web page, not as a feed that is too large. See [Calendar sync](/how-to/calendar-sync).
- **"Sync now" tells a failed lookup from no calendar (#991).** When meeting-api cannot learn which
  calendars are connected, `POST /user/calendar/sync` answers `503` with `Retry-After`, where it answered
  `404 no calendar feed connected`.
