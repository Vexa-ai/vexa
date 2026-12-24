# google: the Gmail and Google Calendar calls the broker has code for.

These calls are not declared in a Connection's record. The limits on them (reading and drafts only, nothing is ever sent) are in this code; the message itself and the cap on drafts are
in `calls/mail_form.py`, which a declared mail call uses too.

| File | What it holds |
|---|---|
| `brain_gmail.py` | the Gmail calls of a Grant, and their limits |
| `gmail_connect.py` | the consent of a Gmail Grant, and its key's renewal and end |
| `providers.py` | consent, key exchange and renewal at Google |
| `provider_base.py` | what the two clients share |
| `calendar_sync.py` | the changes of a calendar since the last look |
| `link_hosts.py` | whose links in a calendar event are meeting links, read from the core |
| `routes_sensors.py` | the sensor's route for those changes, and the person's leave for it |
