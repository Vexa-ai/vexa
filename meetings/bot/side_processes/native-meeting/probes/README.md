# probes

Programs run by hand against a meeting you own, to see one layer of the native meeting process work. They read
their settings from standard input and print counters only: no audio, names or transcript text.

| File | What it shows |
|---|---|
| `join-probe.mjs` | the join alone |
| `capture-probe.mjs` | audio arriving per participant |
| `transcription-probe.mjs` | that audio through the transcription lane |
