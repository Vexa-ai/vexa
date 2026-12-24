/**
 * Sends the numbered sound files while the meeting goes on, and takes them back when the meeting says no.
 *
 * One file at a time, in order, and each stays on disk until the server has it: one that failed is sent again under the
 * same number, so a file whose answer was lost is stored once. With each go the small files beside the sound as they
 * stand, so that a bot that dies leaves a copy that can be replayed up to there.
 *
 * The server holds what it gets as not yet its own. At the end this says that nobody said no (`keep`); a no that could not
 * be passed on is thus never taken for a bot that died.
 *
 * The files that go whole at the end go through here too (`rest`): a no while they go is passed on in the same way.
 *
 * Nothing here throws into the meeting.
 */
import { rm, stat } from 'node:fs/promises';
import type { Invocation } from '../config/index.js';
import { signalEvent } from './events.js';
import { TAPE_PARTS, partPath, type TapePart } from './parts.js';
import type { SoundPart } from './rolling.js';
import { requestSettlement, streamingTapeUploader, type TapeUploader } from './upload-transport.js';

/** What came of the numbered files, for the copy to say itself. */
export interface SentParts {
  /** How many files the sound was cut into. */
  parts: number;
  /** The names of those the server did not take. */
  missing: string[];
}

export interface PartSender {
  /** A sound file is full. */
  add(part: SoundPart): void;
  /** The meeting said no: stop at once, delete what is on disk, and have the server delete what it has. */
  withdraw(): void;
  /** The meeting is over: one more attempt for each file left, or for the withdrawal. After a withdrawal it may be
   *  called again: nothing is on the disk once it is through. */
  finish(): Promise<SentParts>;
  /** Send what goes whole at the end. A no while it goes stops it by the signal, and the server deletes what it has. */
  rest(send: (stopped: AbortSignal) => Promise<unknown>): Promise<void>;
  /** After `finish`, and after the other files went: the meeting ended and nobody said no. */
  keep(): Promise<void>;
}

export interface PartSenderOptions {
  inv: Invocation;
  /** The recording upload address of the launch. */
  url: string;
  /** The address that is told what becomes of the parts. */
  settleUrl: string;
  /** The path of the tape: the files beside it are found by it. */
  tapePath: string;
  /** Asked before each request: false, and nothing is sent. */
  mayLeave: () => boolean;
  /** Whether anybody in this meeting has a way to say no. */
  canSayNo: () => boolean;
  /** This many bytes are no longer on disk. */
  released: (bytes: number) => void;
  upload?: TapeUploader;
  settle?: (keep: boolean) => Promise<string>;
  retryMs?: number;
  withdrawRetryMs?: number;
  timeoutMs?: number;
  finishMs?: number;
}

const RETRY_MS = 30_000;
/** A no is urgent, and its request is small. */
const WITHDRAW_RETRY_MS = 5_000;
const UPLOAD_TIMEOUT_MS = 60_000;
/** For all the sound that is left at the end: the transcript, the log and the last word still have to go
 *  before the forced exit 20 s after a stop signal (orchestrator/signals.ts). */
const FINISH_MS = 8_000;
const KEEP_TRIES = 3;

/** The transcript is written at the end only. */
const BESIDE = (Object.keys(TAPE_PARTS) as TapePart[]).filter((p) => p !== 'captured-signal' && p !== 'transcript');

export function createPartSender(opts: PartSenderOptions): PartSender {
  const upload = opts.upload ?? streamingTapeUploader(opts.inv, opts.url, opts.timeoutMs ?? UPLOAD_TIMEOUT_MS,
    { canSayNo: opts.canSayNo });
  const settle = opts.settle ?? ((keep: boolean) => requestSettlement(opts.inv, opts.settleUrl, keep));
  const waiting: SoundPart[] = [];
  const onDisk = new Set<SoundPart>();
  const besideSent = new Map<TapePart, number>();
  const stop = new AbortController();
  const late = new AbortController();        // the time for the end is over
  const cutOff = AbortSignal.any([stop.signal, late.signal]);
  let parts = 0;
  let tried = false;           // a numbered file may have reached the server, which waits for the last word then
  let reached = false;         // any file may have
  let working: Promise<void> | undefined;
  let withdrawing: Promise<void> | undefined;
  let withdrawn = false;
  let over = false;
  let resend: NodeJS.Timeout | undefined;
  let askAgain: NodeJS.Timeout | undefined;

  let removing: Promise<void> = Promise.resolve();
  const remove = (part: SoundPart): Promise<void> => {
    onDisk.delete(part);
    removing = removing.then(() => rm(part.path, { force: true }))
      .catch((e) => signalEvent('part-delete-failed', { part: part.name, error: String(e) }));
    return removing;
  };
  const maySend = (): boolean => !cutOff.aborted && opts.mayLeave();

  /** True when the server has the file. */
  const send = async (part: SoundPart): Promise<boolean> => {
    tried = reached = true;
    try {
      await upload(part.name, part.path, part.size, cutOff);
    } catch (e) {
      signalEvent('part-upload-failed', { part: part.name, bytes: part.size, error: String(e) });
      return false;
    }
    signalEvent('part-uploaded', { part: part.name, bytes: part.size });
    await remove(part);
    opts.released(part.size - part.headerBytes);
    return true;
  };

  const sendBeside = async (): Promise<void> => {
    for (const part of BESIDE) {
      const path = partPath(opts.tapePath, part);
      const size = await stat(path).then((s) => s.size, () => 0);
      if (!size || size === besideSent.get(part)) continue;
      if (!maySend()) return;
      try {
        await upload(part, path, size, cutOff);
        besideSent.set(part, size);
      } catch (e) {
        signalEvent('part-upload-failed', { part, bytes: size, error: String(e) });
      }
    }
  };

  const work = async (): Promise<void> => {
    let sent = false;
    while (waiting.length && maySend()) {
      if (!await send(waiting[0])) {
        if (over) return;
        resend = setTimeout(() => { resend = undefined; start(); }, opts.retryMs ?? RETRY_MS);
        resend.unref?.();
        break;
      }
      waiting.shift();
      sent = true;
    }
    if (sent && !over) await sendBeside();
  };
  function start(): void {
    if (over || working || resend) return;
    working = work().finally(() => {
      working = undefined;
      // One that filled up while the files beside the sound were sent. One that failed waits for its timer.
      if (waiting.length && maySend()) start();
    });
  }

  const askToWithdraw = (): void => {
    if (withdrawn || withdrawing) return;
    withdrawing = settle(false)
      .then(() => { withdrawn = true; signalEvent('tape-withdrawn', {}); })
      .catch((e) => {
        signalEvent('tape-withdraw-failed', { error: String(e) });
        if (over) return;
        askAgain = setTimeout(askToWithdraw, opts.withdrawRetryMs ?? WITHDRAW_RETRY_MS);
        askAgain.unref?.();
      })
      .finally(() => { withdrawing = undefined; });
  };

  return {
    add(part) {
      parts++;
      onDisk.add(part);
      if (stop.signal.aborted) { void remove(part); return; }
      waiting.push(part);
      start();
    },
    withdraw() {
      if (stop.signal.aborted) return;
      stop.abort();
      clearTimeout(resend);
      waiting.length = 0;
      for (const part of [...onDisk]) void remove(part);
      if (reached) askToWithdraw();
    },
    async finish() {
      over = true;
      clearTimeout(resend);
      clearTimeout(askAgain);
      const timeUp = setTimeout(() => late.abort(), opts.finishMs ?? FINISH_MS);
      await working;
      if (stop.signal.aborted) {
        clearTimeout(timeUp);
        await removing;
        await withdrawing;
        if (reached && !withdrawn) { askToWithdraw(); await withdrawing; }
        return { parts, missing: [] };
      }
      const missing: string[] = [];
      for (const part of waiting.splice(0)) {
        if (!maySend() || !await send(part)) missing.push(part.name);
      }
      clearTimeout(timeUp);
      return { parts, missing };
    },
    async rest(send) {
      if (stop.signal.aborted) return;
      reached = true;
      await send(stop.signal);
    },
    async keep() {
      if (!tried) return;
      for (let i = 1; i <= KEEP_TRIES; i++) {
        if (stop.signal.aborted || !opts.mayLeave()) return;
        try {
          const status = await settle(true);
          signalEvent(status === 'withdrawn' ? 'tape-withdrawn' : 'tape-kept', { parts });
          return;
        } catch (e) {
          signalEvent('tape-keep-failed', { attempt: i, error: String(e) });
        }
      }
    },
  };
}
