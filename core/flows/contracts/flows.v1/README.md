# `flows.v1` — the carrier census

A **carrier** is an event type with exactly one producing domain. The domain that knows the fact
publishes it, fire-and-forget, and a flow *definition* decides what happens next.

This is the only way two domains couple, and it works because **a publish edge is not a
dependency**: a dependency is a call whose answer the caller needs, a publish is a fact handed over.
A domain that publishes into flows therefore does not depend on flows, and runs with no flows
deployed at all — the facts are simply dropped.

`carriers.json` is the census. Registering a carrier promises three things at once — the owner, the
refs a consumer may rely on, and the cardinality. The third matters most:
`exactly_once_per_subject` means the producer holds a **durable stamp** and will not re-emit, and it
is required wherever a consumer takes an irreversible action. `onboarding.completed` triggers
billing on the paid product, so its stamp is written in the same transaction as the account it
describes — the guarantee is the stamp, not the code path, which is why it holds against a replay, a
restore, and a second producer somebody adds later.

| carrier | owner | cardinality |
|---|---|---|
| `onboarding.completed` | identity | exactly once per subject |
| `meeting.completed` | flows | once per occurrence |
| `invite.received` | flows | once per occurrence |
| `desk.unscaffolded` | agent | exactly once per subject |
| `claim.proposed` | agent | once per occurrence |
| `friction.reported` | flows | once per occurrence |
| `workspace.invited` | agent | once per occurrence |
| `routine.paused` | agent | once per occurrence |

`meeting.completed` and `invite.received` are recorded from `core/flows/mcp.tools.v1.json`'s own
`publishes_events`; the two desk carriers from agent-api's `config.v1.json` publish-edge keys. None
of them is asserted afresh: this file is a reading of what the repository already declares, which is
what makes it a census rather than a wish.

`friction.reported` (PRD 40.9 open-decision 8) is owned by **flows**, not agent, even though the
fact it describes is about using the product: the producer is flows-api's own `POST /friction`
route, an in-process `admit()` with no publish-edge and no config.v1 declaration, because the
route and the intake are the same process. That is deliberate — friction is not a domain and has
no product surface beyond `report_friction`, so its one canonical ingestion point lives where the
timeline already lives, and works whether or not the agent domain is deployed at all. `friction.
fixed` (the close-out half) is not registered here yet; it stays on the agent-domain's operator
surface (`friction_dump`/`friction_fixed`) pending a follow-up that gives it the same treatment.

`workspace.invited` (Vexa-ai/vexa#1632) is the third agent-owned carrier and the one that is
easiest to over-promise. It ends in a mail to a stranger, which reads like an irreversible action
and invites `exactly_once_per_subject` — but the subject a membership invite is about is the
INVITE, not the person: a re-invite after an expiry, or the same address at a different role, is a
second fact and must mail again, and deduping it away would leave the inviter told an invitation
went out and the invitee with nothing. So it is `once_per_occurrence`, it holds no stamp, and what
stops one invite mailing twice is a `source_event_id` keyed to the invite. It is published ONLY
for an address that is external to this instance — an invitee who already has an account here is
handed the link in the chat that invited them and no fact is published at all, so the consumer
never has to ask whether the recipient is one of ours.

`desk.unscaffolded` claims exactly-once and its stamp is **the desk itself** rather than a column.
That is a weaker guarantee than `onboarding.completed`'s and it is the right one here: the fact is
re-derivable from the workspace at any time (a directory with no `.scaffolded` in it), the consumer
takes no irreversible action — it puts a row on a queue — and a publish that never lands therefore
loses a card and never loses the fact.

## What reads it

- **`gate:config-contract`** — every `publish-edge` key in a service's `config.v1.json` names its
  carriers, and each must be registered here **owned by that service's domain**. Without the
  cross-check `publishes_events` would be a comment.
- **`gate:schema`** — `validate.mjs` checks the census against `flows.schema.json` and enforces one
  producing domain per carrier (JSON Schema cannot: `uniqueItems` compares whole objects, so two
  entries for one event with different owners both pass).
- **the flows suite** — `test_carrier_census.py` holds the census and the domain manifests in
  agreement in both directions.

## `FlowDefinition` — one version of one flow (ADR-0046)

Beside the census, the contract carries the shape `flow_version` stores and `GET /flows` reads
back: `scope` (`instance` or `user:<uid>`), `name`, `version`, a `trigger` (`event` naming a
carrier, or `schedule` with a five-field UTC cron), `steps` by name and `params` as data. The key is
(scope, name, version). A routine is a user-scoped flow with a schedule trigger and `agent_run`.
Goldens: `FlowDefinition.user-routine.json`, `FlowDefinition.instance-event.json`.

## Sealed

Registered in `shared/docs/calm/architecture.calm.json` (node `flows.v1`) and sealed in `meetings/shared/checks/seals/contracts.json`.
`FlowDefinition` was added back-compatibly and re-sealed (`pnpm seal:contracts`).

_Governed by `shared/docs/docs/governance/architecture.mdx` (P1–P12). This folder owns one concern; its public surface is its `index`/contract; it may depend only on what the dependency-rules allow._
