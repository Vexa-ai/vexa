# mixed-pipeline/src

The door is [`index.ts`](index.ts). Each folder has one concern and its own door:

- [`transcriber/`](transcriber/): the mixed lane, for Zoom, Jitsi and a captured tab;
- [`turns/`](turns/): where a turn starts and ends;
- [`naming/`](naming/README.md): who is speaking;
- [`teams-csrc/`](teams-csrc/README.md): the Microsoft Teams path;
- [`replay/`](replay/): the real lane, offline.

What each file does and the order to read them in: the [module's README](../README.md).
