/**
 * Keeps what the transcript cannot do without until Redis has taken it: finished segments and withdrawals.
 *
 * A write is tried at once. One that fails is held and tried again, oldest first, until it is delivered or the
 * session is over. Storing a segment twice changes nothing (the receiver keys its rows by segment id), so a write
 * whose answer was lost is simply sent again. What a later write about the same segment replaced is left out, so an
 * old text or name never comes back and a withdrawn segment stays withdrawn.
 *
 * A draft is not kept: the next one, or the finished segment, replaces it.
 */

export interface OutboxOptions {
  /** First wait before held writes are tried again (ms); doubles up to `maxRetryMs`. */
  retryMs?: number;
  maxRetryMs?: number;
  log?: (message: string) => void;
}

type Kind = 'draft' | 'finished' | 'withdrawal';

interface Held {
  seq: number;
  kind: Kind;
  ids: string[];
  send(ids: string[]): Promise<void>;
}

export class TranscriptOutbox {
  private readonly retryMs: number;
  private readonly maxRetryMs: number;
  private readonly log: (message: string) => void;
  private seq = 0;
  /** For each segment, the last write about it, and the last one that was not a draft. */
  private readonly last = new Map<string, { any: number; lasting: number }>();
  private held: Held[] = [];
  private inFlight = 0;
  private waitMs: number;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private draining: Promise<void> | undefined;

  constructor(opts: OutboxOptions = {}) {
    this.retryMs = opts.retryMs ?? 1000;
    this.maxRetryMs = opts.maxRetryMs ?? 15_000;
    this.log = opts.log ?? ((m) => console.error(`[bot] transcript: ${m}`));
    this.waitMs = this.retryMs;
  }

  /** Write once now. A failed draft rejects; anything else is held, and the call resolves. `send` gets the ids
   *  that still need this write. */
  async write(kind: Kind, ids: string[], send: (ids: string[]) => Promise<void>): Promise<void> {
    const entry: Held = { seq: ++this.seq, kind, ids, send };
    for (const id of ids) {
      const before = this.last.get(id);
      this.last.set(id, { any: entry.seq, lasting: kind === 'draft' ? before?.lasting ?? 0 : entry.seq });
    }
    this.inFlight++;
    try {
      await send(ids);
    } catch (e) {
      if (kind === 'draft') throw e;
      if (this.held.length === 0) this.log(`a finished segment was not taken (${String(e)}); held and tried again`);
      this.held.push(entry);
      this.held.sort((a, b) => a.seq - b.seq);
      this.retryLater();
    } finally {
      this.inFlight--;
    }
  }

  /** Wait until everything is delivered, at most `budgetMs`. Returns how many writes are still owed. */
  async settle(budgetMs: number): Promise<number> {
    const until = Date.now() + budgetMs;
    while ((this.held.length > 0 || this.inFlight > 0) && Date.now() < until) {
      if (this.held.length > 0) void this.drain();
      await new Promise((r) => setTimeout(r, Math.min(100, Math.max(1, until - Date.now()))));
    }
    const owed = this.held.length + this.inFlight;
    if (owed > 0) this.log(`${owed} finished write(s) still not delivered when the session ended`);
    return owed;
  }

  private retryLater(): void {
    if (this.timer || this.held.length === 0) return;
    this.timer = setTimeout(() => { this.timer = undefined; void this.drain(); }, this.waitMs);
    (this.timer as unknown as { unref?: () => void }).unref?.();
    this.waitMs = Math.min(this.waitMs * 2, this.maxRetryMs);
  }

  /** Send what is held, oldest first, and stop at the first failure. */
  private drain(): Promise<void> {
    this.draining ??= this.sendHeld().finally(() => { this.draining = undefined; this.retryLater(); });
    return this.draining;
  }

  private async sendHeld(): Promise<void> {
    const waited = this.held.length;
    while (this.held.length > 0) {
      const entry = this.held[0]!;
      const ids = entry.ids.filter((id) => this.stands(entry, id));
      if (ids.length > 0) {
        try { await entry.send(ids); } catch { return; }
      }
      this.held = this.held.filter((h) => h !== entry);
    }
    this.waitMs = this.retryMs;
    if (waited > 0) this.log(`${waited} held write(s) delivered`);
  }

  /** A finished segment stands until a later finished one or a withdrawal; a withdrawal until anything later. */
  private stands(entry: Held, id: string): boolean {
    const last = this.last.get(id);
    return entry.seq === (entry.kind === 'withdrawal' ? last?.any : last?.lasting);
  }
}
