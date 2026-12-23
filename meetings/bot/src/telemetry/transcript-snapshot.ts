/**
 * Keeps the transcript as a viewer was left with it, and writes it once at teardown to
 * `<session>.transcript.jsonl`.
 *
 * The bot publishes segments and later withdraws some, so the final transcript is a fold over
 * that stream. The fold is done here, live: a withdrawn draft does not appear, a confirmed one
 * appears once, a renamed speaker shows the final name. It is a snapshot, not a history; the
 * publish stream is the history.
 */
import { mkdirSync } from 'node:fs';
import { appendFile } from 'node:fs/promises';
import { dirname } from 'node:path';

/** Wrap a transcript sink. `publish` and `retract` pass through; `writeSnapshot` returns the row count. */
export function wrapTranscriptWithSnapshot<
  S extends { segment_id: string; start?: number },
  T extends { publish(segment: S): Promise<void>; retract?(ids: string[]): Promise<void> },
>(sink: T, path: string, log: (m: string) => void = (m) => console.log(`[bot] transcript-snapshot: ${m}`)): T & { writeSnapshot: () => Promise<number> } {
  const durable = new Map<string, S>();
  const wrapped = {
    ...sink,
    async publish(segment: S): Promise<void> {
      if (segment?.segment_id) durable.set(segment.segment_id, { ...segment });
      return sink.publish(segment);
    },
    ...(sink.retract
      ? {
        async retract(ids: string[]): Promise<void> {
          for (const id of ids) durable.delete(id);
          return sink.retract!(ids);
        },
      }
      : {}),
    async writeSnapshot(): Promise<number> {
      const rows = [...durable.values()].sort((a, b) => (a.start ?? 0) - (b.start ?? 0));
      try {
        mkdirSync(dirname(path), { recursive: true });
        if (rows.length > 0) await appendFile(path, rows.map((r) => JSON.stringify(r)).join('\n') + '\n', 'utf8');
        log(`${rows.length} row(s) → ${path}`);
      } catch (e) {
        log(`write failed: ${String(e)}`);
      }
      return rows.length;
    },
  };
  return wrapped as T & { writeSnapshot: () => Promise<number> };
}
