# system

Webhooks to the operator's own addresses, set once when the service starts.

`sink.py` sends facts about the service: how a meeting ended, that a bot started, and a failure before it got in. They
are signed with the address's own secret and retried from their own queue, and they never hold `meeting.data`. Webhooks
to a customer's address are one folder up.
