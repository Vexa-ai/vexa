- **Speech unit: built from your checkout.** No release publishes an image of the bundled speech unit, so its
  Compose files now name a local image (`vexa/transcription`, `vexa/transcription-cpu`) that `docker compose up -d --build`
  builds, instead of a published name that could not be pulled. On a CPU, set `MODEL_SIZE=small`. See
  [Deployment](/deployment#transcription-the-separate-gpu-unit). The quick start names every host tool `make all`
  uses, and the upgrade page picks the Compose folders by what the checkout holds.
