/**
 * One sidecar stream beside the tape (captions, transport, observations).
 *
 * Three properties, each for a reason:
 *  - appends are chained, so lines land in arrival order (an activation filed after its own
 *    deactivation describes a meeting that never happened);
 *  - the self-identifying header is written with the first record, so a stream that saw nothing
 *    leaves no file (an empty file would claim a stream that was never observed);
 *  - every line, header included, is admitted against the session's one size cap.
 */
import { mkdirSync } from 'node:fs';
import { appendFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import type { Invocation } from '../config/config.js';
import type { TapeCap } from './cap.js';
import { sidecarHeader } from './headers.js';
import type { SidecarPart } from './parts.js';

export interface Sidecar {
  /** Record one line. Never throws; dropped silently once the tape is capped or disabled. */
  write(record: unknown): void;
  /** Records written so far, header excluded. */
  count(): number;
  /** Resolves when every append so far has landed. The upload reads the file right after. */
  drain(): Promise<void>;
}

export function createSidecar(opts: {
  part: SidecarPart;
  filePath: string;
  inv: Invocation;
  startedAt: number;
  cap: TapeCap;
  /** False when the session's tape is disabled: the sidecars follow it. */
  enabled: () => boolean;
  /** Replace the file append (tests assert without a disk). */
  writeLine?: (line: string) => void;
  log: (m: string) => void;
}): Sidecar {
  const { part, filePath, cap } = opts;
  let faults = 0;
  let chain: Promise<void> = Promise.resolve();
  let headerWritten = false;
  let count = 0;

  const append = (line: string): void => {
    chain = chain
      .then(async () => {
        // A session with an injected frame writer may have no directory yet.
        try { mkdirSync(dirname(filePath), { recursive: true }); } catch { /* the append reports it */ }
        await appendFile(filePath, line, 'utf8');
      })
      .catch((e) => { if (faults++ < 5) opts.log(`${part} write failed: ${String(e)}`); });
  };
  const push = opts.writeLine ?? append;

  return {
    count: () => count,
    drain: () => chain,
    write(record: unknown): void {
      if (!opts.enabled() || cap.isCapped()) return;
      try {
        const line = JSON.stringify(record) + '\n';
        if (!headerWritten) {
          const header = JSON.stringify(sidecarHeader(part, opts.inv, opts.startedAt)) + '\n';
          if (!cap.admit(header)) return;
          headerWritten = true;
          push(header);
        }
        if (!cap.admit(line)) return;
        count++;
        push(line);
      } catch { /* must never throw into capture */ }
    },
  };
}
