- **Lite: `make up` no longer takes another container for its database.** A running container whose name only
  contained `vexa-lite-postgres` (or the local speech container's name) made `make up` skip starting it and fail
  about two minutes later. Each sidecar is now found by its exact name.
