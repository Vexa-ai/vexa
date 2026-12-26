# desktop/src/tests

One file per rule of the desktop host; `pnpm test` runs each with `tsx`. They start `startDesktop()` on free ports,
with no meeting and no transcription service. Only `desktop-e2e.live.test.ts` needs a real one, and skips without it.
