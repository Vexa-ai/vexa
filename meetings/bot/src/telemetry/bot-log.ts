/**
 * Tees the bot's console into `<session>.botlog.txt`, so the running commentary a person debugs
 * from outlives the container.
 *
 * The one file that may be truncated: past the byte budget the head is kept, the tail rolls, and
 * a marker in between says how many bytes were dropped. A person reading that marker is not
 * misled; a replay never reads this file.
 */
import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';

/** Bytes of log kept per session before the middle is dropped. */
export const DEFAULT_MAX_BOTLOG_BYTES = 50 * 1024 * 1024;
/** The share of that budget held for the tail. The head is written straight through. */
const BOTLOG_TAIL_FRACTION = 0.2;

/** Start the tee. `stop` restores the console and writes the marker and the kept tail. */
export function startBotLogSidecar(
  path: string,
  opts: { maxBytes?: number; console?: Partial<Console>; now?: () => number } = {},
): { stop: () => void; bytes: () => number; truncated: () => boolean } {
  const maxBytes = opts.maxBytes ?? DEFAULT_MAX_BOTLOG_BYTES;
  const headBudget = Math.max(1, Math.floor(maxBytes * (1 - BOTLOG_TAIL_FRACTION)));
  const tailBudget = Math.max(1, maxBytes - headBudget);
  const target = (opts.console ?? console) as Record<string, (...a: unknown[]) => void>;
  const methods = ['log', 'info', 'warn', 'error', 'debug'] as const;
  const original: Partial<Record<string, (...a: unknown[]) => void>> = {};
  let head = 0;
  let dropped = 0;
  let tail: string[] = [];
  let tailBytes = 0;
  let stopped = false;
  let faults = 0;

  try { mkdirSync(dirname(path), { recursive: true }); } catch { /* best-effort */ }

  const write = (line: string): void => {
    if (head + line.length <= headBudget) {
      head += line.length;
      try { appendFileSync(path, line, 'utf8'); } catch (e) { if (faults++ < 3) original.error?.(`[bot] botlog write failed: ${String(e)}`); }
      return;
    }
    // Past the head budget the tail ROLLS: the newest `tailBudget` bytes survive, everything
    // between the two is counted and named rather than silently missing.
    tail.push(line);
    tailBytes += line.length;
    while (tailBytes > tailBudget && tail.length > 1) { dropped += tail[0].length; tailBytes -= tail.shift()!.length; }
  };

  const fmt = (level: string, args: unknown[]): string => {
    const body = args.map((a) => {
      if (typeof a === 'string') return a;
      try { return JSON.stringify(a); } catch { return String(a); }
    }).join(' ');
    return `${new Date(opts.now?.() ?? Date.now()).toISOString()} ${level} ${body}\n`;
  };

  for (const m of methods) {
    const prev = target[m];
    if (typeof prev !== 'function') continue;
    original[m] = prev;
    target[m] = (...args: unknown[]): void => {
      try { write(fmt(m.toUpperCase(), args)); } catch { /* a log tap must never break the bot */ }
      prev.apply(target, args);
    };
  }

  return {
    bytes: () => head + tailBytes,
    truncated: () => dropped > 0,
    stop(): void {
      if (stopped) return;
      stopped = true;
      for (const m of methods) if (original[m]) target[m] = original[m]!;
      if (tail.length === 0) return;
      const marker = `\n───── ${dropped} bytes of log dropped here (session exceeded the ${maxBytes}-byte cap; head and tail kept) ─────\n\n`;
      try { appendFileSync(path, marker + tail.join(''), 'utf8'); } catch { /* best-effort */ }
      tail = [];
    },
  };
}
