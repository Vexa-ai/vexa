/**
 * RecordingSink adapter (2b) — the recording.v1 PER-CHUNK durable upload path, behind the
 * orchestrator's RecordingSink port (`close(key)`).
 *
 * recording.v1 has TWO halves (both in @vexa/recording): ACQUIRE (the browser MediaRecorder tap →
 * timeslice chunks, capture/recording-tap.ts) and DELIVER (this file). #491/#412: the 0.12
 * bot ACCUMULATED every chunk in Node memory (createRecordingAssembler) and uploaded ONE master at
 * graceful close — so a SIGKILL/OOM mid-meeting lost the WHOLE recording (V2/#412), and a multi-hour
 * master rode one 30s-timeout POST that fails permanently on a slow link. This sink instead uploads
 * EACH timeslice the moment it is produced via RecordingService.uploadChunk (retry+backoff), so a
 * crash leaves every FINISHED part durable in object storage; the master is assembled SERVER-SIDE on
 * the first GET /recordings/{id}/master or …/raw (meeting-api finalize-on-read). No meeting-length
 * blob ever sits in Node memory or rides one long POST.
 *
 * Contract that must hold (or the recording 404s / splits / never completes):
 *   • session_uid == inv.connectionId — the eager-created MeetingSession the server resolves the
 *     upload against (bots/spawn). NOT nativeMeetingId / a master key (the old uploadMaster fallbacks
 *     would 404 SessionNotFound or fold into the wrong recording).
 *   • the empty is_final chunk is the COMPLETED signal — forward it (do NOT drop it).
 *   • close(key) is the final-signal FALLBACK: the live Stop race routinely drops the trailing
 *     is_final MediaRecorder chunk (the WS closes before it flushes), so on close we POST one empty
 *     is_final upload IF none was sent — the server then flips the recording to COMPLETED. Fires once.
 *   • uploads are serialized on an internal promise queue so parts land in seq order. A transient
 *     failure (meeting-api restarting: DNS/refused/5xx) is retried for up to 2 min
 *     (RecordingService DEFAULT_CHUNK_RETRY) while later chunks wait in the queue; only a chunk that
 *     still fails after that is logged-and-skipped — the master assembles from the parts that DID arrive.
 *   • what is missing is said, not hidden: a restarted recorder, a lost chunk and a recorder that was
 *     dead at the end are reported as `gaps` on every later upload (RecordingContinuity), so the
 *     recording's record reads incomplete instead of merely short.
 *
 * L4-gated: the full page→Node→HTTP loss path is proven only by a live compose run. The SINK half
 * (per-chunk upload, correct seq/isFinal/session_uid, the close fallback) is offline-provable
 * (recording/tests/chunk-sink.test.ts) — the P22/#224-class regression pin the 0.12 in-memory bot lacked. The
 * assembler stays in @vexa/recording (the desktop composition root still uses it) — only the cloud
 * bot's wiring changes.
 */
import { redactUrlsIn } from '@vexa/join/url-redaction';
import { RecordingService, type RecordingContinuity, type RecordingMasterFormat } from '@vexa/recording';
import type { Invocation } from '../config/index.js';
import type { RecordingSink } from '../orchestrator/ports.js';

/** The RecordingSink extended with the chunk ingress the capture bridge's MediaRecorder tap pumps
 *  into. The orchestrator only sees close(key); the bridge holds the BotRecordingSink to feed chunks
 *  as they arrive from the page-side recorder. */
export interface BotRecordingSink extends RecordingSink {
  /** One recording.v1 chunk for `key`: monotonic seq, the COMPLETED-signal flag, format, bytes. */
  chunk(key: string, seq: number, isFinal: boolean, format: RecordingMasterFormat, bytes: Uint8Array, startedAtMs?: number, info?: ChunkInfo): void;
  /** The recorder could not be started in the page; `error` says why. */
  startFailed(error: unknown): void;
  /** What the terminal lifecycle event says when the meeting ended and nothing of it was recorded;
   *  undefined before the end, and for a recording that has any audio. */
  report(): Record<string, unknown> | undefined;
}

/** `recording_fault` of the terminal lifecycle event. */
export interface RecordingFault {
  kind: 'start_failed' | 'nothing_recorded' | 'not_supported';
  detail?: string;
}

/** The recording of a session that cannot record: it takes nothing, and says recording was not done. It gives no
 *  `reason`: the run's own reason (a failed join, a notice that could not be posted) is the one the meeting keeps. */
export function recordingNotSupported(detail: string): BotRecordingSink {
  const fault: RecordingFault = { kind: 'not_supported', detail };
  return {
    chunk: () => { /* nothing is recorded */ },
    startFailed: () => { /* nothing is started */ },
    close: () => { /* nothing to close */ },
    report: () => ({ recording_fault: fault }),
  };
}

/** What the page's recorder knows about a chunk's place in the recording (@vexa/record-chunker). */
export interface ChunkInfo {
  /** The restart this chunk was recorded after. */
  part?: { firstSeq: number; startedAtMs: number; stoppedAtMs: number; reason: string };
  /** On the final chunk: since when nothing was being recorded. */
  stopped?: { atMs: number; reason: string };
}

/** Recording part interval (ms) — VEXA_RECORDING_TIMESLICE_MS, default 15000; an invalid or
 *  non-positive value falls back to the default. */
export function recordingTimesliceMs(raw: string | undefined = process.env.VEXA_RECORDING_TIMESLICE_MS): number {
  const n = raw ? parseInt(raw, 10) : NaN;
  return Number.isFinite(n) && n > 0 ? n : 15000;
}

/** Deliver ONE recording.v1 chunk. The default uploads to inv.recordingUploadUrl via
 *  RecordingService.uploadChunk; tests inject a fake to assert per-chunk delivery without HTTP. */
export type ChunkUploader = (
  seq: number, isFinal: boolean, format: RecordingMasterFormat, bytes: Uint8Array, startedAtMs?: number,
  continuity?: RecordingContinuity,
) => void | Promise<void>;

export interface RecordingSinkOptions {
  inv: Invocation;
  /** Override the chunk uploader (tests inject this to assert per-chunk upload without a live
   *  receiver). Default = HTTP upload to inv.recordingUploadUrl via RecordingService.uploadChunk. */
  uploadChunk?: ChunkUploader;
  log?: (msg: string) => void;
  /** The recorder's chunk interval; no data for three of them at the end is a gap. */
  timesliceMs?: number;
  now?: () => number;
}

/** The default chunk uploader: POST each chunk to meeting-api's internal upload endpoint via the
 *  shipped RecordingService.uploadChunk (multipart, retry+backoff, structured chunk-loss logging).
 *  session_uid is inv.connectionId — the server resolves the eager-created MeetingSession by it. */
function defaultChunkUploader(inv: Invocation, log: (m: string) => void): ChunkUploader {
  const url = inv.recordingUploadUrl;
  const meetingId = inv.meeting_id ?? 0;
  const sessionUid = inv.connectionId ?? '';
  const token = inv.token ?? '';  // the session's MeetingToken — the bot's only credential
  const svc = new RecordingService(meetingId, sessionUid);
  return async (seq, isFinal, format, bytes, startedAtMs, continuity) => {
    if (!url) {
      log(`recording: no recordingUploadUrl — chunk ${seq} (${bytes.length}B, isFinal=${isFinal}) NOT uploaded`);
      return;
    }
    await svc.uploadChunk(url, token, Buffer.from(bytes), seq, isFinal, format, startedAtMs, continuity);
  };
}

/**
 * Build the recording sink. Each chunk(...) uploads immediately (serialized in seq order); close(key)
 * sends the empty is_final fallback exactly once if the tap never delivered its own final chunk.
 */
export function createBotRecordingSink(opts: RecordingSinkOptions): BotRecordingSink {
  const log = opts.log ?? (() => { /* silent by default */ });
  const upload = opts.uploadChunk ?? defaultChunkUploader(opts.inv, log);

  const now = opts.now ?? Date.now;
  const timesliceMs = opts.timesliceMs ?? recordingTimesliceMs();

  let queue: Promise<void> = Promise.resolve();       // serialize uploads → parts land in seq order
  let ended = false;                                   // close() was called: the meeting is over
  let startError: string | undefined;
  let anyChunk = false;                                // did the tap ever deliver a chunk?
  let finalSent = false;                               // has an is_final chunk been sent? (fallback guard)
  let maxSeq = -1;                                     // highest seq seen → the fallback's seq
  let recordingStartedAtMs: number | undefined;
  let lastFormat: RecordingMasterFormat = 'webm';      // format for the empty-final fallback

  // ── what is missing ──
  interface Gap { fromMs: number; toMs: number; reason: string }   // epoch ms
  const gaps: Gap[] = [];
  const parts: { chunk_seq: number; started_at_ms: number }[] = [];
  let restarted = false;
  const arrivedAt = new Map<number, number>();         // data chunks: seq → arrival, epoch ms
  let lastDataAt: number | undefined;
  /** A part's first chunk whose upload failed. */
  let held: { seq: number; format: RecordingMasterFormat; bytes: Uint8Array; gap: Gap } | null = null;

  const gap = (fromMs: number, toMs: number, reason: string): Gap => {
    const g = { fromMs, toMs, reason };
    if (toMs > fromMs) {
      gaps.push(g);
      log(`recording: ${Math.round((toMs - fromMs) / 1000)}s missing (${reason})`);
    }
    return g;
  };

  const continuity = (): RecordingContinuity | undefined => {
    const origin = recordingStartedAtMs ?? parts[0]?.started_at_ms ?? arrivedAt.values().next().value;
    const rel = origin === undefined ? [] : gaps
      .map((g) => ({ start_ms: Math.max(0, Math.round(g.fromMs - origin)), end_ms: Math.round(g.toMs - origin), reason: g.reason }))
      .filter((g) => g.end_ms > g.start_ms)
      .sort((a, b) => a.start_ms - b.start_ms);
    if (!restarted && rel.length === 0) return undefined;
    return {
      ...(restarted ? { parts: parts.map((p) => ({ ...p })) } : {}),
      ...(rel.length ? { gaps: rel } : {}),
    };
  };

  const knownPart = (part: NonNullable<ChunkInfo['part']>): boolean =>
    restarted && parts.some((p) => p.chunk_seq === part.firstSeq);

  /** Whether a chunk opens the part it is marked with: it starts a WebM file, and the part begins after
   *  every chunk already taken. */
  const opensPart = (seq: number, bytes: Uint8Array, part: NonNullable<ChunkInfo['part']>): boolean =>
    isWebmHeader(bytes) && Number.isInteger(part.firstSeq) && part.firstSeq > maxSeq && part.firstSeq <= seq
    && Number.isFinite(part.startedAtMs) && Number.isFinite(part.stoppedAtMs);

  /** Account for one data chunk; returns the time its audio covers from. */
  const arrive = (seq: number, at: number, part?: ChunkInfo['part']): number => {
    const known = parts[parts.length - 1];
    let from = lastDataAt ?? recordingStartedAtMs ?? at - timesliceMs;
    if (part && !knownPart(part)) {
      restarted = true;
      parts.push({ chunk_seq: part.firstSeq, started_at_ms: Math.round(part.startedAtMs) });
      gap(part.stoppedAtMs, part.startedAtMs, part.reason);
      from = part.startedAtMs;
    } else if (!known) {
      parts.push({ chunk_seq: seq, started_at_ms: Math.round(from) });
    }
    arrivedAt.set(seq, at);
    lastDataAt = at;
    return from;
  };

  /** The recording is over: account for chunks that never arrived and for a recorder dead at the end. */
  const conclude = (at: number, finalSeq: number, stopped?: ChunkInfo['stopped']): void => {
    let prev: number | undefined = recordingStartedAtMs;
    for (let seq = 0; seq < finalSeq; seq++) {
      const got = arrivedAt.get(seq);
      if (got === undefined && prev !== undefined) gap(prev, prev + timesliceMs, 'chunk_lost');
      prev = got ?? (prev === undefined ? undefined : prev + timesliceMs);
    }
    if (stopped) gap(stopped.atMs, at, stopped.reason);
    else if (lastDataAt !== undefined && at - lastDataAt > 3 * timesliceMs) gap(lastDataAt, at, 'recorder_stalled');
  };

  const enqueue = (seq: number, isFinal: boolean, format: RecordingMasterFormat, bytes: Uint8Array, info?: ChunkInfo): void => {
    const at = now();
    anyChunk = true;
    if (seq > maxSeq) maxSeq = seq;
    lastFormat = format;
    const from = bytes.length > 0 ? arrive(seq, at, info?.part) : at;
    if (isFinal && !finalSent) conclude(at, bytes.length > 0 ? seq + 1 : seq, info?.stopped);
    if (isFinal) finalSent = true;
    queue = queue.then(async () => {
      // A part is unreadable without its first chunk, which holds the container's header. When that
      // one could not be uploaded, it goes out again before the next chunk of the same part — under
      // its own number, so that an upload that timed out but was stored is replaced, not doubled.
      if (held && isWebmHeader(bytes)) held = null;
      const again = held;
      if (again && gaps.includes(again.gap)) gaps.splice(gaps.indexOf(again.gap), 1);
      try {
        if (again) {
          try {
            await upload(again.seq, false, again.format, again.bytes, recordingStartedAtMs, continuity());
            held = null;
          } catch (e) {
            if (!isFinal) throw e;
            gaps.push(again.gap);                      // the end of the recording is told even so
          }
        }
        await upload(seq, isFinal, format, bytes, recordingStartedAtMs, continuity());
      } catch (e) {
        log(`recording: chunk ${seq} (isFinal=${isFinal}) upload failed — continuing: ${String(e)}`);
        if (held && !gaps.includes(held.gap)) gaps.push(held.gap);
        if (bytes.length === 0) return;
        const lost = gap(from, at, 'chunk_upload_failed');
        if (isWebmHeader(bytes)) held = { seq, format, bytes, gap: lost };
      }
    });
  };

  return {
    chunk: (_key, seq, isFinal, format, bytes, startedAtMs, info) => {
      if (bytes.length > 0 && info?.part && !knownPart(info.part) && !opensPart(seq, bytes, info.part)) {
        log(`recording: chunk ${Number(seq)} (${bytes.length}B) does not start a new part — not taken`);
        return;
      }
      if (Number.isFinite(startedAtMs) && startedAtMs! > 0 && recordingStartedAtMs === undefined) recordingStartedAtMs = startedAtMs;
      enqueue(seq, isFinal, format, bytes, info);
    },
    startFailed: (error) => { startError ??= redactUrlsIn(String(error)).slice(0, FAULT_DETAIL_MAX); },
    report: () => {
      if (!ended || lastDataAt !== undefined) return undefined;
      const fault: RecordingFault = startError ? { kind: 'start_failed', detail: startError } : { kind: 'nothing_recorded' };
      return {
        recording_fault: fault,
        reason: startError ? 'recording_failed: the recorder could not start' : 'recording_failed: nothing was recorded',
      };
    },
    close: (_key) => {
      ended = true;
      // Final-signal FALLBACK: if the live Stop race dropped the trailing is_final chunk, send one
      // empty is_final so the server flips the recording COMPLETED. No-op for a never-fed session
      // (no phantom recording), and at most once (a real is_final already set finalSent).
      if (anyChunk && !finalSent) enqueue(maxSeq + 1, true, lastFormat, new Uint8Array(0));
      return queue;
    },
  };
}

const FAULT_DETAIL_MAX = 300;

/** True when `bytes` starts a webm container (EBML magic) rather than continuing one. */
const isWebmHeader = (bytes: Uint8Array): boolean =>
  bytes.length >= 4 && bytes[0] === 0x1a && bytes[1] === 0x45 && bytes[2] === 0xdf && bytes[3] === 0xa3;
