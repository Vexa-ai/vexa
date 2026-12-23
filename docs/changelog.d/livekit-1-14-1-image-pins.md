- **Calls run LiveKit v1.14.1; storage runs versitygw v1.12.0.** Compose, Helm and the call test move from
  LiveKit v1.13.11, whose `pion/dtls` had two critical and one high advisory; the configuration is unchanged.
  The storage sidecar of Lite and Compose moves from v1.10.0, for the fixes in its Alpine and Go; an existing
  volume is read as it is. The opt-in `llm-shim` moves to LiteLLM v1.103.11. All are pinned by digest.
- **The brain's pooler and edge images take Alpine's security updates when they are built**, OpenSSL 3.5.10
  among them, and the transcription images take Debian's and Ubuntu's. What stays open in the third-party
  images is listed in `security/known-advisories.md`.
