# side_processes

Processes the bot starts beside itself. `native-meeting/` is the only one: a meeting joined through a
platform's own SDK, for an operator's private image. Capability modules receive ports into these processes;
they never import service internals. Native processes communicate through versioned contracts.
