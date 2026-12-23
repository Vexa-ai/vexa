# orchestrator/aloneness

Decides from the remote audio, not from a participant count, that everyone else has left. `monitor.ts` holds
the whole rule: activity, the silence window, and the checks that tell a silent room from a capture that has
gone deaf.
