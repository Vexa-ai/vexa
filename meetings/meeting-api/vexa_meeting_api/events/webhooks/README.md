# webhooks

Outbound deliveries in the webhook.v1 shape: to the endpoint a customer configured (untrusted, so
every URL passes the outbound guard) and to the operator's own targets (`system/`). A delivery that
fails for a reason a retry can cure waits in Redis and is sent again on a schedule. For an operator's own
target that includes a refusal such as 401 or 404, which passes once its secret or its route is right again.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `router.py` | `GET /webhooks/deliveries` |
| `envelope.py` | the webhook.v1 envelope, and the meeting.data keys that never leave |
| `signing.py` | the HMAC signature and its verifier |
| `attempt.py` | one signed POST and what its answer means; the first send and every retry share it |
| `sink.py` | `WebhookSink`: delivery to a customer's endpoint |
| `customer.py` | an event to the endpoint a meeting carries: sent, logged, written to its owner's history |
| `speaker_erased.py` | the event `transcript.speaker_erased` |
| `retry_queue.py` | the Redis lists, the entry shape, the backoff schedule |
| `retry_worker.py` | `drain_retry_queue`: one crash-safe sweep, as its steps |
| `ledger.py` | a person's delivery history, on Redis |
| `ports.py` | `Transport`, `DeliveryLedger` |
| `http_transport.py` | `Transport` over httpx: pinned for customers, plain for the operator |
| `fakes.py` | a ledger in memory, a receiver that records |
| `errors.py` | the ways the operator's configuration can be wrong |
| `system/` | the operator's targets; see its README |

Which addresses may be called is decided by the shared guard, `vexa_shared.outbound_url`.
