- **A container already being removed no longer fails cleanup (#1373).** On Docker, when another
  removal of the same bot or agent container is running, the runtime waits until it is gone instead of
  reporting a 409 failure. A container that does not go is still reported.
