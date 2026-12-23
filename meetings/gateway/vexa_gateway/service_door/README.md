# service_door

The service door: how a separate flows engine and the services of this deployment reach each other, on a
port of its own. There is no door without its key.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `app.py` | the door as an app of its own: check the key, find the call on a list, ask for a ticket where the call acts for a person, and send it on with this deployment's own credentials |
| `calls.py` | every call the door lets through |
| `tickets.py` | the tickets the door asks for: who signed one, whether it fits the call, and whether it was used before |
| `meeting_link.py` | reads the platform and the meeting out of a pasted link: a copy of the Meeting API's file, held equal by a check |
| `subject_ticket.py` | who signed a ticket and whether it still holds (`subject-ticket.v1`) |
