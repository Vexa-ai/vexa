- **Join fixes reach bots without an image build: signed join bundles.** `@vexa/join` can now be
  published as one signed file (`join-bundle publish`) and rolled out by rule to test rooms, people,
  workspaces or a percentage of meetings (`join-bundle rollout`), with a one-command rollback. A bot
  runs a bundle only when its ed25519 signature verifies under a key baked into its image, and falls
  back to its own join on any failure. Which version ran, and why a bundle was refused, is stored on
  each meeting (`data.join_bundle`). Off unless meeting-api's `VEXA_JOIN_BUNDLE_PREFIX` is set.
