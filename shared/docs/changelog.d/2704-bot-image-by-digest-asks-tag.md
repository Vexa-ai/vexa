- **Compose: a bot image pinned by its digest alone is no longer called an image from before 0.14.**
  `BROWSER_IMAGE=vexaai/vexa-bot@sha256:…` was refused with that message. A digest does not say the release,
  so the start still stops, and now asks for the tag in front of the digest
  (`vexaai/vexa-bot:<its tag>@sha256:…`), which it then checks.
