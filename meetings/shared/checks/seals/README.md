# seals

What was last reviewed, as hashes. One file for each thing that is sealed:

| File | What it covers | Written by |
|---|---|---|
| `contracts.json` | every published contract outside `brain/`, by its folder: one hash of its schemas and of the rules written in Python beside them | `pnpm seal:contracts` |
| `schema.json` | the database the services declare: every table and column | `pnpm seal:schema` |

The brain seals its own contracts under `brain/shared/`. A seal is written together with the change it
belongs to, never alone; `node shared/checks/gates.mjs contract-version` and `db-schema` compare them.
