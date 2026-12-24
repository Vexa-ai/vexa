/**
 * The connection to the customer's receiver: prove both sides, send in order, drop what a slow or lost receiver cannot
 * take, connect again. `message` and `sound` return at once whatever the receiver does.
 */
import { randomBytes } from 'node:crypto';
import WebSocket from 'ws';
import { guardedLookup, validateUrl, type Resolver } from '@vexa/transcribe-whisper';
import type { Gap, Message } from './messages.js';
import { connectHeaders, isProof } from './wire.js';

const KEEP_MS = 5_000;
const PROOF_WAIT_MS = 10_000;
const PROOFS_FAILED_MAX = 3;
const RETRY_MAX_MS = 30_000;
const CLOSE_WAIT_MS = 2_000;
/** How often the receiver is pinged. A connection whose last ping has no answer by the next one is taken for lost. */
const PING_MS = 30_000;
/** What may wait in the socket itself, where it can no longer be taken back: about a second of one voice. */
const IN_SOCKET_BYTES = 32 * 1024;
/** The most sound kept, whatever its age: 5 s of about 13 voices at once. */
const KEEP_BYTES = 2 * 1024 * 1024;

export interface SenderOptions {
  url: string;
  secret: string;
  /** What a receiver is told first on every connection: the meeting, then the streams that stand. */
  greeting: () => Message[];
  /** Whether sound goes out now. If not, sound kept over a lost connection is given up when the receiver comes back: the
   *  greeting then states no stream it could belong to. */
  soundOn?: () => boolean;
  log: (line: string) => void;
  /** Opens a socket to a checked address; replaced in tests, whose receiver is on this machine. */
  dial?: (url: string, headers: Record<string, string>) => Promise<WebSocket>;
  /** Answers names in place of DNS, in tests. */
  resolver?: Resolver;
  now?: () => number;
  retryMs?: number;
  pingMs?: number;
}

type Waiting =
  | { kind: 'message'; text: string }
  | { kind: 'sound'; bytes: Buffer; timeMs: number; since: number };

/** Dial the address only where it reaches a public host: checked now, and again by the lookup the socket uses. */
async function dialPublic(url: string, headers: Record<string, string>, resolver?: Resolver): Promise<WebSocket> {
  if (!url.startsWith('wss://')) throw new Error('the address must be wss://');
  await validateUrl(`https://${url.slice('wss://'.length)}`, { what: 'participant audio address', resolver });
  return new WebSocket(url, {
    headers,
    lookup: guardedLookup(resolver) as never,
    followRedirects: false,
    handshakeTimeout: PROOF_WAIT_MS,
    perMessageDeflate: false,
    maxPayload: 4096,
  });
}

export class Sender {
  private readonly dial: NonNullable<SenderOptions['dial']>;
  private readonly now: () => number;
  private readonly retryMs: number;
  private socket: WebSocket | undefined;
  private accepted = false;
  private waiting: Waiting[] = [];
  private keptBytes = 0;
  private lost: Gap | undefined;
  private attempts = 0;
  private proofsFailed = 0;
  private retry: NodeJS.Timeout | undefined;
  private ping: NodeJS.Timeout | undefined;
  private closed = false;
  private drained: (() => void) | undefined;

  constructor(private readonly options: SenderOptions) {
    this.dial = options.dial ?? ((url, headers) => dialPublic(url, headers, options.resolver));
    this.now = options.now ?? Date.now;
    this.retryMs = options.retryMs ?? 1_000;
    void this.connect();
  }

  /** Between connections a message is not kept: the greeting of the next one states how things stand. */
  message(message: Message): void {
    if (!this.accepted) return;
    this.waiting.push({ kind: 'message', text: JSON.stringify(message) });
    this.pump();
  }

  sound(bytes: Buffer, timeMs: number): void {
    if (this.closed) return;
    this.waiting.push({ kind: 'sound', bytes, timeMs, since: this.now() });
    this.keptBytes += bytes.length;
    this.dropOld();
    this.pump();
  }

  /** Forget everything not yet sent. What the socket already holds goes with the connection. */
  forget(): void {
    this.waiting = [];
    this.keptBytes = 0;
    if (this.accepted && this.socket && this.socket.bufferedAmount > 0) this.socket.terminate();
  }

  /** Say goodbye and close, in at most four seconds: two to send what waits, two for the receiver's answer. */
  async close(): Promise<void> {
    if (this.closed) return;
    this.message({ type: 'bye' });
    this.closed = true;
    clearTimeout(this.retry);
    const socket = this.socket;
    if (!socket) return;
    if (this.accepted) await this.within(CLOSE_WAIT_MS, (done) => { this.drained = done; this.pump(); });
    this.waiting = [];
    await this.within(CLOSE_WAIT_MS, (done) => { socket.once('close', done); socket.close(1000); });
    socket.terminate();
  }

  private async within(ms: number, start: (done: () => void) => void): Promise<void> {
    await new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, ms);
      start(() => { clearTimeout(timer); resolve(); });
    });
  }

  private async connect(): Promise<void> {
    const challenge = randomBytes(32).toString('hex');
    const headers = connectHeaders(this.options.secret, challenge, String(Math.floor(this.now() / 1000)));
    let socket: WebSocket;
    try {
      socket = await this.dial(this.options.url, headers);
    } catch (e) {
      this.options.log(`not connected: ${(e as Error).name}`);
      this.connectLater();
      return;
    }
    // The meeting may have ended while the address was looked up.
    if (this.closed) { socket.on('error', () => { /* closing */ }); socket.terminate(); return; }
    this.socket = socket;
    let proofTimer: NodeJS.Timeout | undefined;
    let opened = false;
    let judged = false;
    const refuse = (why: string): void => {
      judged = true;
      this.proofsFailed++;
      this.options.log(`the receiver did not prove itself (${why})`);
      socket.terminate();
    };
    socket.on('open', () => { opened = true; proofTimer = setTimeout(() => { if (!judged) refuse('no answer'); }, PROOF_WAIT_MS); });
    socket.on('message', (data, isBinary) => {
      if (judged) return;
      if (isBinary || !isProof(this.options.secret, challenge, data.toString())) { refuse('wrong proof'); return; }
      judged = true;
      clearTimeout(proofTimer);
      this.keepAlive(socket);
      this.welcome();
    });
    // The error's own text may name the address, which can hold something private.
    socket.on('error', (e: NodeJS.ErrnoException) => this.options.log(`connection error: ${e.code ?? e.name}`));
    socket.on('close', () => {
      clearTimeout(proofTimer);
      if (this.socket !== socket) return;
      clearInterval(this.ping);
      if (opened && !judged && !this.closed) refuse('closed without an answer');
      this.socket = undefined;
      this.accepted = false;
      this.waiting = this.waiting.filter((w) => w.kind === 'sound');
      this.drained?.();
      this.connectLater();
    });
  }

  /** A network path can die without a word; TCP alone may notice only after many minutes. */
  private keepAlive(socket: WebSocket): void {
    let answered = true;
    socket.on('pong', () => { answered = true; });
    this.ping = setInterval(() => {
      if (socket.readyState !== WebSocket.OPEN) return;
      if (!answered) { this.options.log('connection lost: no answer to a ping'); socket.terminate(); return; }
      answered = false;
      socket.ping();
    }, this.options.pingMs ?? PING_MS);
    this.ping.unref?.();
  }

  private welcome(): void {
    if (this.options.soundOn?.() === false) this.dropSound(() => true);
    this.accepted = true;
    this.attempts = 0;
    this.proofsFailed = 0;
    this.options.log('the receiver accepted');
    // Ahead of everything that waits, a gap included: the first message is always `hello`.
    for (const message of this.options.greeting()) this.socket?.send(JSON.stringify(message));
    this.pump();
  }

  private connectLater(): void {
    if (this.closed) return;
    if (this.proofsFailed >= PROOFS_FAILED_MAX) {
      this.options.log('given up for this meeting: the receiver never proved itself');
      this.closed = true;
      this.waiting = [];
      return;
    }
    const wait = Math.min(this.retryMs * 2 ** this.attempts++, RETRY_MAX_MS);
    this.retry = setTimeout(() => void this.connect(), wait);
    this.retry.unref?.();
  }

  private pump(): void {
    const socket = this.socket;
    if (!socket || !this.accepted || socket.readyState !== WebSocket.OPEN) return;
    this.dropOld();
    while (this.waiting.length && socket.bufferedAmount < IN_SOCKET_BYTES) {
      if (this.lost) {
        const gap = this.lost;
        this.lost = undefined;
        socket.send(JSON.stringify(gap));
      }
      const next = this.waiting.shift()!;
      if (next.kind === 'sound') this.keptBytes -= next.bytes.length;
      socket.send(next.kind === 'sound' ? next.bytes : next.text, () => this.pump());
    }
    if (!this.waiting.length && socket.bufferedAmount === 0) this.drained?.();
  }

  private dropOld(): void {
    const oldest = this.now() - KEEP_MS;
    this.dropSound((since) => since < oldest || this.keptBytes > KEEP_BYTES);
  }

  /** What is dropped is told as a gap. */
  private dropSound(which: (since: number) => boolean): void {
    this.waiting = this.waiting.filter((w) => {
      if (w.kind === 'message' || !which(w.since)) return true;
      this.keptBytes -= w.bytes.length;
      this.countLost(w.timeMs);
      return false;
    });
  }

  private countLost(timeMs: number): void {
    const at = Math.round(timeMs);
    if (this.lost) {
      this.lost = { ...this.lost, from_ms: Math.min(this.lost.from_ms, at), to_ms: Math.max(this.lost.to_ms, at),
        frames: this.lost.frames + 1 };
      return;
    }
    this.lost = { type: 'gap', from_ms: at, to_ms: at, frames: 1, reason: this.accepted ? 'slow_receiver' : 'disconnected' };
  }
}
