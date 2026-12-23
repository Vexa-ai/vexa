# transcript-rendering/src

Front door: `index.ts`.

- `types.ts` — the segment, group and message shapes.
- `state.ts` — the two-map state: confirmed segments and each speaker's pending ones.
- `manager.ts` — `createTranscriptManager`: applies transcript messages to that state.
- `dedup.ts` — upsert, sort and per-speaker deduplication of segments.
- `grouping.ts` — consecutive segments of one speaker → one group.
- `timestamps.ts` — parses a timestamp as UTC when it names no zone.
- `*.test.ts` — unit tests (`npm test`).
