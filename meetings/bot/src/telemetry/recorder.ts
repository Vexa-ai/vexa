/**
 * The recorder for one session: a header line, then every frame and speaker hint in arrival
 * order, with the caption, transport and observation streams in sidecar files beside it.
 *
 * Capture never waits on it and never hears from it: frames are buffered and flushed on a size or
 * time threshold, every write fault is logged and dropped, and reaching the size cap stops the
 * tape while the meeting goes on; the observations then say from when the sound is missing. The
 * sidecars exist because captured-signal.v1 is sealed at three record types; a fourth inside the
 * tape would make stored sessions fail their own contract.
 */
import { appendFileSync, mkdirSync } from 'node:fs';
import { appendFile } from 'node:fs/promises';
import { join } from 'node:path';
import { isMixedLanePlatform, type Invocation } from '../config/index.js';
import { rmsOf } from '../capture/frame-taps.js';
import { type CaptionCapableSink, type TeamsCaptionRecord } from '../capture/teams-captions.js';
import { type CsrcCapableSink, type CsrcRecord } from '../capture/transport-edges.js';
import { type ObservationCapableSink, type ObservationRecord } from '../capture/observations.js';
import type { CapturedFrame, HintEvent } from '../orchestrator/ports.js';
import { createTapeCap, resolveMaxTapeBytes } from './cap.js';
import { signalEvent } from './events.js';
import { sessionHeader } from './headers.js';
import { TAPE_PARTS, partPath, sessionName, type SidecarPart } from './parts.js';
import { rollingSoundWriter, type SoundPart } from './rolling.js';
import { createSidecar, type Sidecar } from './sidecar.js';

/** Where the tape's lines land. `append` receives whole newline-terminated lines. */
export interface SignalWriter {
  append(chunk: string): Promise<void>;
  end(): Promise<void>;
}

/** The default writer: one plain file, appended to. */
export function fileSignalWriter(path: string): SignalWriter {
  return {
    append: (chunk) => appendFile(path, chunk, 'utf8'),
    async end() { /* nothing to finalize for a plain file */ },
  };
}

/** The sink the capture bridge tees into: frames and hints (the tape) plus the sidecar streams. */
export type CaptureSignalSink = CaptionCapableSink & CsrcCapableSink & ObservationCapableSink;

export interface CaptureSignalRecorder {
  sink: CaptureSignalSink;
  /** The tape: `<dir>/<session>.captured-signal.jsonl`. */
  path: string;
  /** `<session>.captions.jsonl`: the platform's own captions, a second attribution source. */
  captionsPath: string;
  /** `<session>.csrc.jsonl`: the transport's account of who was audible when, on the frames' clock. */
  csrcPath: string;
  /** `<session>.observations.jsonl`: what the capture path noticed, each producer's payload verbatim. */
  observationsPath: string;
  /** `<session>.botlog.txt`: written by `bot-log.ts`. */
  botlogPath: string;
  /** `<session>.transcript.jsonl`: written by `transcript-snapshot.ts`. */
  transcriptPath: string;
  /** Bytes admitted and not released: the header and every recorded line, sidecars included. */
  bytesWritten(): number;
  /** So many recorded bytes were sent and deleted, and the size cap has room for them again. */
  release(bytes: number): void;
  /** Write into the closed copy how many files its sound was cut into, and which of them were not sent. */
  tellParts(sent: { parts: number; missing: string[] }): Promise<void>;
  /** True once the size cap stopped the tape. The meeting is unaffected. */
  isCapped(): boolean;
  /** Flush buffered lines, drain the sidecars, stop the timer. Idempotent; never throws. */
  close(): Promise<void>;
}

export interface RecorderOptions {
  /** Directory for the session file (file writer). Created if absent. */
  dir?: string;
  /** Inject a writer (S3 adapter / test spy). Overrides `dir`. */
  writer?: SignalWriter;
  /** Flush cadence + buffer cap — tuned so a crash loses at most ~flushMs of signal. */
  flushMs?: number;
  maxBufferBytes?: number;
  /** Hard ceiling on tape bytes; past it the writer stops and the meeting continues. */
  maxBytes?: number;
  /** Cut the sound into numbered files of about this size, and say when one is full. Not with a `writer`. */
  cut?: { partBytes: number; onPart: (part: SoundPart) => void };
  /** Override the caption sidecar's line writer (tests assert without touching a disk). */
  captionWriter?: (line: string) => void;
  /** Override the CSRC sidecar's line writer (tests assert without touching a disk). */
  csrcWriter?: (line: string) => void;
  /** Override the observations sidecar's line writer (tests assert without touching a disk). */
  observationWriter?: (line: string) => void;
  log?: (m: string) => void;
  now?: () => number;
}

const DEFAULT_DIR = process.env.VEXA_CAPTURE_SIGNAL_DIR ?? '/tmp/captured-signal';
const DEFAULT_FLUSH_MS = 2000;
const DEFAULT_MAX_BUFFER = 1 << 20; // 1 MiB of pending lines

/**
 * Start recording one session. The header is written at once, before capture starts, so even a
 * session with no frames leaves a file that says what it was.
 */
export function createCaptureSignalRecorder(inv: Invocation, opts: RecorderOptions = {}): CaptureSignalRecorder {
  const log = opts.log ?? ((m: string) => console.log(`[bot] capture-signal: ${m}`));
  const now = opts.now ?? Date.now;
  const startedAt = now();
  const dir = opts.dir ?? DEFAULT_DIR;
  const path = join(dir, `${sessionName(inv)}${TAPE_PARTS['captured-signal'].suffix}`);

  const headerLine = JSON.stringify(sessionHeader(inv, startedAt)) + '\n';
  let writer: SignalWriter | null = null;
  let flushing: Promise<void> = Promise.resolve();
  try {
    if (opts.writer) {
      writer = opts.writer;
      // Chain the header into the flush sequence so it always precedes frame lines.
      flushing = writer.append(headerLine).catch((e) => log(`header write failed: ${String(e)}`));
    } else {
      mkdirSync(dir, { recursive: true });
      // Header lands synchronously so even a zero-frame session leaves an attributable file.
      appendFileSync(path, headerLine, 'utf8');
      writer = opts.cut ? rollingSoundWriter({ path, header: headerLine, ...opts.cut }) : fileSignalWriter(path);
    }
  } catch (e) {
    // A broken writer disables recording for the session — capture is never affected.
    log(`disabled (writer init failed): ${String(e)}`);
    writer = null;
  }

  let buf: string[] = [];
  let bufBytes = 0;
  let seq = 0;
  let hints = 0;
  let faults = 0;
  const maxBuffer = opts.maxBufferBytes ?? DEFAULT_MAX_BUFFER;

  const maxBytes = opts.maxBytes ?? resolveMaxTapeBytes();
  const cap = createTapeCap(maxBytes, (bytes) => {
    signalEvent('tape-capped', {
      path, max_bytes: maxBytes, bytes, frames: seq, hints,
      note: 'tape stopped; the meeting continues unaffected',
    });
    // The copy says itself that it is partial: no sound, hint, caption, transport edge or observation after `t` is in
    // it. The transcribe answers, the transcript and the bot's log are outside the cap and go on to the end.
    aboutTheTape({ kind: 'tape-capped', max_bytes: maxBytes, frames: seq, hints });
  }, writer ? Buffer.byteLength(headerLine) : 0);

  const flush = (): Promise<void> => {
    if (!writer || buf.length === 0) return flushing;
    const chunk = buf.join('');
    buf = [];
    bufBytes = 0;
    const w = writer;
    // Serialize flushes so lines never interleave out of order.
    flushing = flushing
      .then(() => w.append(chunk))
      .catch((e) => { if (faults++ < 5) log(`flush failed (frames dropped): ${String(e)}`); });
    return flushing;
  };

  const timer = writer ? setInterval(() => { void flush(); }, opts.flushMs ?? DEFAULT_FLUSH_MS) : null;
  timer?.unref?.();

  // The sidecars append line by line, off the frame writer: they carry a few lines a second, and a
  // caption can never reorder or delay an audio line.
  const sidecar = (part: SidecarPart, writeLine?: (line: string) => void): Sidecar =>
    createSidecar({ part, filePath: partPath(path, part), inv, startedAt, cap, enabled: () => writer !== null, writeLine, log });
  const captions = sidecar('captions', opts.captionWriter);
  const csrc = sidecar('csrc', opts.csrcWriter);
  const observations = sidecar('observations', opts.observationWriter);

  const aboutTheTape = (observation: ObservationRecord['observation']): void => observations.last({
    type: 'observation', t: now(), source: 'tape', lane: isMixedLanePlatform(inv.platform) ? 'mixed' : 'gmeet', observation,
  } satisfies ObservationRecord);

  const sink: CaptureSignalSink = {
    // The mixed lane's speaker hints arrive out-of-band; without them a replay of this session
    // has audio but no way to attribute it (the gmeet lane binds its name onto the frame instead).
    captureHint(hint: HintEvent): void {
      if (!writer || cap.isCapped()) return;
      try {
        const line = JSON.stringify(hint) + '\n';
        if (!cap.admit(line)) return;
        buf.push(line);
        bufBytes += line.length;
        hints++;
        if (bufBytes >= maxBuffer) void flush();
      } catch { /* must never throw into capture */ }
    },
    captureFrame(frame: CapturedFrame): void {
      if (!writer || cap.isCapped()) return;
      try {
        // The bridge tap supplies seq/rms; derive them here if a caller doesn't (ports.ts).
        const full = {
          ...frame,
          seq: frame.seq ?? seq,
          rms: frame.rms ?? rmsOf(new Float32Array(Buffer.from(frame.pcm, 'base64').buffer)),
        };
        const line = JSON.stringify(full) + '\n';
        // Gate BEFORE advancing seq, so the seq counter never skips numbers a replay would read as
        // dropped frames — a capped tape ends cleanly rather than looking corrupted.
        if (!cap.admit(line)) return;
        seq = full.seq + 1;
        buf.push(line);
        bufBytes += line.length;
        if (bufBytes >= maxBuffer) void flush();
      } catch { /* must never throw into capture */ }
    },
    captureCaption(caption: TeamsCaptionRecord): void { captions.write(caption); },
    captureCsrc(rec: CsrcRecord): void { csrc.write(rec); },
    captureObservation(rec: ObservationRecord): void { observations.write(rec); },
  };

  if (writer) signalEvent('tape-started', { path, max_bytes: maxBytes, platform: inv.platform });

  let closed = false;
  return {
    sink,
    path,
    captionsPath: partPath(path, 'captions'),
    csrcPath: partPath(path, 'csrc'),
    observationsPath: partPath(path, 'observations'),
    botlogPath: partPath(path, 'botlog'),
    transcriptPath: partPath(path, 'transcript'),
    bytesWritten: () => cap.bytes(),
    isCapped: () => cap.isCapped(),
    release: (bytes) => cap.release(bytes),
    async tellParts({ parts, missing }) {
      aboutTheTape({ kind: 'tape-parts', parts, missing });
      await observations.drain();
    },
    async close(): Promise<void> {
      if (closed) return;
      closed = true;
      if (timer) clearInterval(timer);
      try {
        await flush();
        await writer?.end();
        // Drain the sidecars too — the teardown upload reads these files the moment close()
        // returns, so an un-awaited tail would ship a truncated sidecar.
        await captions.drain();
        await csrc.drain();
        await observations.drain();
        log(`session written: ${path} (${seq} frames, ${hints} hints, ${captions.count()} captions, `
          + `${csrc.count()} csrc, ${observations.count()} observations)`);
      } catch (e) {
        log(`close failed: ${String(e)}`);
      }
    },
  };
}
