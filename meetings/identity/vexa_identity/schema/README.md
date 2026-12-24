# schema — the v0.12 backing-stack SQLAlchemy source-of-truth

`models.py` defines the identity + meeting tables (User, APIToken, Meeting, Transcription,
MeetingSession). `sync.py` is `ensure_schema()` — idempotent, additive, never-drops convergence
(the parent's no-alembic discipline). The dead `recordings`/`media_files` tables are dropped —
see `MIGRATION-0001-drop-recordings.md`. The org as a first-class object (`orgs`, `org_members`,
`users.org_id`, one default org per install) is `MIGRATION-0008-orgs.md`. The workspace principal (`principals`) is
`MIGRATION-0009-principals.md`. The workspace registry (`workspaces`, `memberships`, `invites`: who may enter a workspace, out of git) is `MIGRATION-0009-workspace-registry.md`. The credential class (`api_tokens.kind`) is
`MIGRATION-0010-token-kind.md`; every sign-in credential ending with its cookie (a data pass, run on
each boot) is `MIGRATION-0011-sign-in-credential-expiry.md`. Removing stored Zoom host tokens (`zak`) from `meetings.data` and masking the passcodes stored
diagnostics quoted, an out-of-band data pass run by an operator, is `MIGRATION-0012-scrub-zoom-host-tokens.md`. Finding keys
and sessions by a hash (`api_tokens.token_hash`), and the operator command that erases their stored
values, is `MIGRATION-0013-token-hash.md`. Legal holds and ages after which meetings are erased (`legal_holds`,
`retention_policies`, and the trigger on `meetings`) are `MIGRATION-0014-retention-and-hold.md`.
Who read which meeting (`read_log`, with the triggers of
`read_log_guard.py` that keep its rows) is `MIGRATION-0015-read-log.md`.

`data_steps.py` holds the steps that fill or correct rows after a change of the tables, and `locks.py` how long a
step waits for a lock before it is tried again. `key_hashes.py` finishes the hashes of the stored keys in the
migration step, trying again for a few minutes.

**Upgrade path:** the 0.10 → 0.12 convergence is validated against a full production migration
(July 2026), together with the out-of-band steps in `MIGRATION-0002` and `MIGRATION-0005`. The
operator-facing runbook is `shared/docs/docs/changelog.mdx` § *Upgrade runbook: 0.10 to 0.12.x*. A 0.10
database goes straight to this schema with `../upgrade_from_0_10.py`, run by hand
(`shared/docs/docs/upgrade-from-0-10.mdx`).

_Governed by `shared/docs/docs/governance/architecture.mdx`. This folder owns one concern; its public surface is its `index`/contract; it may depend only on what the dependency-rules allow._
