# contracts — the brick's three sealed boundaries

`event.v1` (envelope in: type · source_id · opaque refs · provenance — no behavior, no
capabilities), `step.v1` (refs + effect_key in → receipt out), `status.v1` (the projection the
terminal/operator reads). Schemas + goldens land here as the real adapters land; registration in
shared/docs/calm/architecture.calm.json follows the repo's contract-version gate.

The event types a flow may react to, each with its one producing domain, are the carrier census in
[`meetings/shared/contracts/flows.v1`](../../../meetings/shared/contracts/flows.v1/README.md).

`event.v2` is the **sealed fact envelope** (PRD 0.13.4 D8): the producer computes who a fact reaches
(`audience`, `owner`, `visibility`, a card's lifecycle coordination fields) and seals it per
producer; `POST /events` verifies it and admission starts a person's flow when the person is the
subject or in the audience. Its `fact_envelope.py` is the canonical copy the crm outbox and the
flows intake vendor (parity fact `fact-envelope`). Unsealed while in development.
