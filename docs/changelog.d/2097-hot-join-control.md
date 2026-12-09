- **Hot join control: ship a join fix, a retry policy or a bot rule without an image build.** The
  `@vexa/join` module can be published as a signed, content-addressed bundle (`join-bundle publish`)
  that bots verify (sha256 + Ed25519 against keys baked into the image) and load at start, falling back
  to the baked module with a recorded reason on any failure. Every join retry/timeout is one
  `join_policy` object, and which bot joins (own / company / guest account) is a rule. meeting-api
  chooses bundle, policy and bot rule per launch from one rollout document — default pointer,
  percentage, per-workspace or per-person allowlist, test rooms — and records the choice in
  `meetings.data.join_control`; rollback is `join-bundle rollback`. Off unless `VEXA_JOIN_CONTROL=on`.
  See the join module README.
