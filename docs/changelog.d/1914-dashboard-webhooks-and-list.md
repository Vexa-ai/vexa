- **Dashboard: webhooks save, and their history is real (#1914, #1981).** The Webhooks page saves the address,
  signing secret and events through `PUT /user/webhook`; it used to fail and store nothing. Delivery History
  lists what was sent, with each outcome, and says so when it cannot be read. See [Webhooks](/webhooks).
- **Dashboard: the running meeting is on top (#1227).** The list is ordered as the API orders it: meetings
  not yet finished first, then by the time of the meeting instead of the time the row was created.
- **Dashboard: other sites cannot frame it (#2010).** Pages send `X-Frame-Options: DENY` and
  `Content-Security-Policy: frame-ancestors 'none'`, except the browser view under `/b/`, which the dashboard
  frames itself. If you embed the dashboard in a page of your own, that page stops showing it.
