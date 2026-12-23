# models.v1 — the model catalog — SEALED

The models a deployment offers, in the two shapes that cross a boundary (P4, P14):

| Shape | Who writes it | Who reads it |
|---|---|---|
| `Catalog` | the operator — `VEXA_MODEL_CATALOG` in agent-api's environment (compose `.env`, Helm `models.catalog`) | agent-api, at boot (`control_plane/model_providers`) |
| `ModelList` | agent-api — `GET /api/models/catalog` | the terminal's model picker, the MCP's `models_list` tool |

A `Catalog` declares **providers** (one per endpoint the deployment reaches, each naming the
**adapter** that resolves it) and **models** on them (a catalog `id`, a display name, the model's id
at the provider — required: every entry is a real model, never a placeholder — capabilities — including the effort levels a chat may pick (`reasoning_efforts`,
`default_effort`) — an optional `max_output_tokens`, who may pick it, and at most one default). A credential is only ever
a reference — `secret_ref: env:VEXA_MODEL_SECRET_<NAME>` — never a value; agent-api refuses a catalog with anything
credential-shaped written inline, and names the field rather than the value when it does.

A `ModelList` is one person's view: only the models they may pick (an `admins` model is absent for
everyone else), their `default`,
and — when asked for one chat — that chat's own pick (`selected`) and effort pick
(`selected_effort`), and `running`: the model that chat's worker was started on (`null` before
any turn). It carries no endpoint, no
credential and no request setting: those never leave agent-api.

The adapter kinds (`openai_compatible`, `openrouter`, `anthropic`) are held equal to the
adapter table in `core/agent/control_plane/model_providers/adapters/` by
`core/agent/tests/test_model_catalog.py`. Adding a kind is a new adapter module and a new enum entry,
which is a `models.v2` or a human re-seal (`gate:contract-version`).

**Re-sealed 2026-10-11, narrowed before release:** the `custom` adapter kind (a person's own
endpoint offered as a pseudo-model) is gone from `Adapter`, and `CatalogModel.model` is required.
agent-api refuses a catalog that still declares `custom` with a sentence naming the fix. `models.v1`
had not shipped in any release, so no deployed catalog is broken by the narrowing.

**Re-sealed 2026-10-14, additive:** `ModelList.running` (optional, string or null) was added so
the composer can show the model a chat's worker runs while a new pick is pending. A reader that
ignores it is unaffected.

`gate:schema` validates `golden/` against the schema (`validate.mjs`); the Python side validates
through `contracts.validate_model_catalog_errors` / `validate_model_list`. Design:
[ADR-0043](../../../../shared/docs/adr/0043-model-choice-catalog-behind-a-provider-port.md).
