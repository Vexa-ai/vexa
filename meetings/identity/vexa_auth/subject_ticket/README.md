# vexa_auth/subject_ticket

A subject ticket is a producer's signature over a person's own event: whom it is about, which calls it
opens, and until when. It serves deployments that still run the separate flows engine, which acts for
people through the Gateway's service door. Without that engine nothing here is used.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `classes.py` | what a ticket may open, who may issue it, and the longest life of each kind |
| `ticket.py` | make a ticket, read one, and the header it travels in |

The Meeting API signs tickets, the Gateway checks them. The contract is `subject-ticket.v1`.
