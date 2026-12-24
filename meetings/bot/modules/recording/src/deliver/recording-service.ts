/**
 * One recording on its way to the receiver: uploaded chunk by chunk as it is captured, or
 * accumulated into a WAV file on disk and uploaded whole.
 */

import * as fs from 'fs';
import * as path from 'path';
import { log, logJSON } from '../log';
import { BYTES_PER_SAMPLE, WAV_HEADER_BYTES, float32ToInt16PCM, wavHeader } from '../wav';
import { multipartBody, postMultipart, UploadRejected, type MultipartBody, type Part } from './multipart';
import { DEFAULT_CHUNK_RETRY, isTransientUploadError, withRetry, type ChunkRetryPolicy } from './retry';

/** Tries and first wait (doubled each time) of a whole file's upload. */
const WHOLE_FILE = { attempts: 4, baseDelayMs: 1000 };

/** What a recording that did not run through in one piece says about itself (recording.v1). Both lists
 *  are cumulative: each upload carries everything known so far, so no single lost chunk hides a gap. */
export interface RecordingContinuity {
  /** The separately started containers the chunks belong to, in order. Absent: one container. */
  parts?: { chunk_seq: number; started_at_ms: number }[];
  /** Times that are missing from the recording, in ms from its start. */
  gaps?: { start_ms: number; end_ms: number; reason: string }[];
}

export interface RecordingServiceOptions {
  /** Override parts of DEFAULT_CHUNK_RETRY. */
  chunkRetry?: Partial<ChunkRetryPolicy>;
}

export class RecordingService {
  private filePath: string;
  private file: fs.WriteStream | null = null;
  private totalSamples = 0;
  private isFinalized = false;
  private startTime = 0;
  private readonly chunkRetry: ChunkRetryPolicy;

  constructor(
    private meetingId: number,
    private sessionUid: string,
    private sampleRate: number = 16000,
    private channels: number = 1,
    options: RecordingServiceOptions = {},
  ) {
    this.filePath = this.pathFor('wav');
    this.chunkRetry = { ...DEFAULT_CHUNK_RETRY, ...(options.chunkRetry ?? {}) };
  }

  // ── Piece by piece ──────────────────────────────────────────────────────

  /**
   * Upload one chunk; sequence numbers start at 0. Each is stored on arrival, so a bot that is killed
   * leaves what it has sent. `isFinal` on the last one tells the receiver that the recording is
   * complete; without it the recording stays "in progress". Throws when the retries are spent.
   */
  async uploadChunk(
    callbackUrl: string,
    token: string,
    chunkData: Buffer,
    chunkSeq: number,
    isFinal: boolean,
    format: string = 'webm',
    startedAtMs?: number,
    continuity?: RecordingContinuity,
  ): Promise<void> {
    const metadata = {
      ...this.metadata(format, this.sinceStartSeconds(), chunkData.length),
      capture_started_at_ms: startedAtMs,
      parts: continuity?.parts,
      gaps: continuity?.gaps,
      chunk_seq: chunkSeq,
      is_final: isFinal,
    };
    const body = multipartBody(`----VexaRecordingChunk${Date.now()}${chunkSeq}`, [
      metadataPart(metadata),
      { name: 'chunk_seq', body: String(chunkSeq) },
      { name: 'is_final', body: isFinal ? 'true' : 'false' },
      { name: 'file', filename: `recording.${chunkSeq}.${format}`, contentType: `audio/${format}`, body: chunkData },
    ]);

    const chunk = { chunk_seq: chunkSeq, is_final: isFinal };
    const size = { chunk_size_bytes: chunkData.length };
    const policy = this.chunkRetry;
    const firstAttemptAt = Date.now();
    const attempts = await withRetry(() => this.send(callbackUrl, token, body), (err, attempt) => {
      const elapsedMs = Date.now() - firstAttemptAt;
      const delayMs = Math.min(policy.maxDelayMs, policy.baseDelayMs * 2 ** (attempt - 1));
      const transient = isTransientUploadError(err);
      const failure = { elapsed_ms: elapsedMs, transient, http_status: err?.httpStatus, error_message: err?.message };
      if (attempt < policy.minAttempts || (transient && elapsedMs + delayMs <= policy.budgetMs)) {
        this.record('warn', 'Chunk upload attempt failed; will retry', {
          ...chunk, attempt, attempts_min: policy.minAttempts, retry_budget_ms: policy.budgetMs,
          retry_delay_ms: delayMs, ...failure,
        });
        return delayMs;
      }
      this.record('error', 'Chunk upload failed permanently', {
        ...chunk, ...size, attempts: attempt, ...failure, error_name: err?.name,
      });
      return null;
    });
    this.record('info', 'Chunk uploaded', { ...chunk, ...size, attempts });
  }

  /** Upload one file of a live HLS recording under its own name (the playlist's relative names must
   *  resolve). `startedAtMs` is the recorder's wall-clock start; `isFinal` marks the last playlist. */
  async uploadHlsFile(
    url: string, token: string, data: Buffer, name: string, isFinal: boolean, startedAtMs?: number,
  ): Promise<void> {
    await this.send(url, token, multipartBody(`----VexaHls${Date.now()}`, [
      metadataPart({ session_uid: this.sessionUid, name, is_final: isFinal, capture_started_at_ms: startedAtMs }),
      { name: 'file', filename: name, contentType: 'application/octet-stream', body: data },
    ]));
  }

  // ── As one file ─────────────────────────────────────────────────────────

  /** Open the file and write a placeholder header. */
  start(): void {
    log(`[Recording] Starting recording to ${this.filePath}`);
    this.file = fs.createWriteStream(this.filePath);
    this.file.write(wavHeader(this.sampleRate, this.channels, 0));
    this.totalSamples = 0;
    this.isFinalized = false;
    this.startTime = Date.now();
  }

  /** Append float samples, converted to 16-bit PCM. */
  appendChunk(audioData: Float32Array): void {
    this.appendPCMBuffer(float32ToInt16PCM(audioData));
  }

  /** Append 16-bit PCM as it is. */
  appendPCMBuffer(buffer: Buffer): void {
    if (!this.file || this.isFinalized) return;
    this.file.write(buffer);
    this.totalSamples += buffer.length / BYTES_PER_SAMPLE;
  }

  /** Write a finished recording (a browser's blob) as the file, in its own format. Returns the path. */
  async writeBlob(data: Buffer, format: string = 'wav'): Promise<string> {
    const blobPath = this.pathFor(format);
    await fs.promises.writeFile(blobPath, data);
    this.filePath = blobPath;
    this.isFinalized = true;
    log(`[Recording] Wrote ${data.length} bytes blob to ${blobPath}`);
    return blobPath;
  }

  /** Close the file and write the real sizes into its header. Returns the path. */
  async finalize(): Promise<string> {
    if (this.isFinalized) return this.filePath;
    this.isFinalized = true;
    const file = this.file;
    if (!file) throw new Error('No write stream — recording was not started');
    await new Promise<void>((resolve) => file.end(() => resolve()));

    const fd = fs.openSync(this.filePath, 'r+');
    fs.writeSync(fd, wavHeader(this.sampleRate, this.channels, this.totalSamples * BYTES_PER_SAMPLE), 0, WAV_HEADER_BYTES, 0);
    fs.closeSync(fd);
    log(`[Recording] Finalized: ${this.filePath} (${fs.statSync(this.filePath).size} bytes, `
      + `${this.getDurationSeconds().toFixed(1)}s, ${this.totalSamples} samples)`);
    return this.filePath;
  }

  /** Upload the finished file, finalizing it first if needed. Throws after the last try. */
  async upload(callbackUrl: string, token: string): Promise<void> {
    const filePath = await this.finalize();
    const data = await fs.promises.readFile(filePath);
    const format = path.extname(filePath).slice(1) || 'wav';
    const durationSeconds = format === 'wav' ? this.getDurationSeconds() : this.sinceStartSeconds();
    log(`[Recording] Uploading ${data.length} bytes to ${callbackUrl}`);

    const body = multipartBody(`----VexaRecording${Date.now()}`, [
      metadataPart(this.metadata(format, durationSeconds, data.length)),
      { name: 'file', filename: `recording.${format}`, contentType: `audio/${format}`, body: data },
    ]);
    await withRetry(() => this.send(callbackUrl, token, body), (err, attempt) => {
      if (attempt === WHOLE_FILE.attempts) {
        this.record('error', 'Upload failed permanently', {
          attempts: attempt, error_message: err?.message, error_name: err?.name,
          file_size_bytes: data.length, duration_seconds: durationSeconds,
        });
        return null;
      }
      const delayMs = WHOLE_FILE.baseDelayMs * 2 ** (attempt - 1);
      this.record('warn', 'Upload attempt failed; will retry', {
        attempt, attempts_max: WHOLE_FILE.attempts, retry_delay_ms: delayMs, error_message: err?.message,
      });
      return delayMs;
    });
  }

  /** Delete the file. Never throws. */
  async cleanup(): Promise<void> {
    try {
      if (!fs.existsSync(this.filePath)) return;
      await fs.promises.unlink(this.filePath);
      log(`[Recording] Cleaned up ${this.filePath}`);
    } catch (err: any) {
      log(`[Recording] Cleanup error: ${err.message}`);
    }
  }

  getFilePath(): string { return this.filePath; }
  getStartTime(): number { return this.startTime; }
  getDurationSeconds(): number { return this.totalSamples / this.sampleRate; }
  getFileSizeBytes(): number {
    try { return fs.statSync(this.filePath).size; } catch { return 0; }
  }

  // ── Shared ──────────────────────────────────────────────────────────────

  private pathFor(format: string): string {
    return path.join('/tmp', `recording_${this.meetingId}_${this.sessionUid}.${format}`);
  }

  private sinceStartSeconds(): number | undefined {
    return this.startTime > 0 ? (Date.now() - this.startTime) / 1000 : undefined;
  }

  /** What a file and a chunk both say about themselves. */
  private metadata(format: string, durationSeconds: number | undefined, sizeBytes: number): Record<string, unknown> {
    return {
      meeting_id: this.meetingId,
      session_uid: this.sessionUid,
      format,
      sample_rate: this.sampleRate,
      channels: this.channels,
      duration_seconds: durationSeconds,
      file_size_bytes: sizeBytes,
    };
  }

  /** One POST. Throws UploadRejected on an answer outside 2xx. */
  private async send(url: string, token: string, body: MultipartBody): Promise<void> {
    const { status, text } = await postMultipart(url, token, body);
    if (status && status >= 200 && status < 300) {
      this.record('info', 'Upload successful', { http_status: status });
      return;
    }
    this.record('warn', 'Upload returned non-2xx', { http_status: status, response_body_preview: text.slice(0, 500) });
    throw new UploadRejected(status, text);
  }

  /** One structured log record that names the recording. */
  private record(level: 'info' | 'warn' | 'error', msg: string, fields: Record<string, unknown>): void {
    logJSON({
      level, msg: `[Recording] ${msg}`, ...fields,
      recording_meeting_id: this.meetingId, recording_session_uid: this.sessionUid,
    });
  }
}

function metadataPart(metadata: Record<string, unknown>): Part {
  return { name: 'metadata', contentType: 'application/json', body: JSON.stringify(metadata) };
}
