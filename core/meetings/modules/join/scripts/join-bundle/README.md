# join/scripts/join-bundle — the join-bundle library

`lib.mjs` holds the pure parts of `../join-bundle.mjs`: the esbuild build, the ed25519 signature
(`vexa-join-bundle.v1\n<sha256>\n`), the `join-rollout.v1` document edits, and a minimal SigV4 S3
client (path-style PUT/GET; no SDK dependency). The bot's verifier is
`core/meetings/services/bot/src/join-module.ts`; meeting-api's reader of the rollout document is
`bot_spawn/join_bundle.py`. Tests: `../join-bundle.test.mjs`.
