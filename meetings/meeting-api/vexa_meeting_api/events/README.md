# events

What others are told about meetings: webhooks, and facts for an events API.

`from vexa_meeting_api.events import bus` publishes the facts; `from vexa_meeting_api.events import webhooks` is the door to webhooks.

| File | Why it exists |
|---|---|
| `__init__.py` | says which module to import for what; it exports nothing |
| `bus.py` | meeting facts handed to an outside events API (flows, at `VEXA_FLOWS_API_URL`): a meeting started, completed, or was shared |
| `ticket.py` | the subject ticket on a meeting fact (subject-ticket.v1), for a gateway that runs a service door |
| `subject_ticket.py` | how a subject ticket is made and read (a copy of `subject-ticket.v1`, held equal by a check) |
| `webhooks/` | outbound deliveries (webhook.v1) to a customer's endpoint and to the operator's targets |

## Tests

`tests/` proves that a fact carries the owner's ticket, and that a missing key never stops a publish.
