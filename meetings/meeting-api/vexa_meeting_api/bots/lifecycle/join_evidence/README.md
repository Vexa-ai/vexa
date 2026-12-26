# lifecycle/join_evidence

Why a bot did not get in. A failed join is stored with two typed answers beside the sealed
lifecycle.v1 completion reason: what happened, and whose it is.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `reasons.py` | the vocabulary: `JoinFailureReason`, `JoinFailureAttribution` and their two tables |
| `classify.py` | from a producer's signals to a reason and an owner; reads its message and its times |
| `evidence.py` | the `join_evidence` block: build it, read a producer's, derive it from an event |
| `platform_response.py` | the platform's answer, kept as codes and digests, never as free text |

The reliability measure is the share of failed joins whose attribution is `system_fault`. Nothing here may change
a join: what cannot be read makes the evidence poorer, never the callback fail.

Tests: [`tests/`](tests).
