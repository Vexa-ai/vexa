# service_door

The service door: how a separate flows engine and the services of this deployment reach each other, on a
port of its own. There is no door without its key.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `app.py` | the door as an app of its own: every call it lets through, the key check, the ticket a call for a person needs, and the forward with this deployment's own credentials |
| `meeting_link.py` | reads the platform and the meeting out of a pasted link: a copy of the Meeting API's file, held equal by a check |
| `subject_ticket.py` | who signed a ticket and whether it still holds (`subject-ticket.v1`) |
