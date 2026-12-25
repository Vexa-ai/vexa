/**
 * One recording on its way to the receiver: each chunk, and each file of a live HLS recording,
 * uploaded as it is made.
 */

import { logJSON } from '../log';
import { multipartBody, postMultipart, UploadRejected, type MultipartBody, type Part } from './multipart';
import { DEFAULT_CHUNK_RETRY, isTransientUploadError, withRetry, type ChunkRetryPolicy } from './retry';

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
  private readonly chunkRetry: ChunkRetryPolicy;

  constructor(
    private meetingId: number,
    private sessionUid: string,
    private sampleRate: number = 16000,
    private channels: number = 1,
    options: RecordingServiceOptions = {},
  ) {
    this.chunkRetry = { ...DEFAULT_CHUNK_RETRY, ...(options.chunkRetry ?? {}) };
  }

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
      ...this.metadata(format, chunkData.length),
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
      if (transient && (attempt < policy.minAttempts || elapsedMs + delayMs <= policy.budgetMs)) {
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

  /** What a chunk says about itself. */
  private metadata(format: string, sizeBytes: number): Record<string, unknown> {
    return {
      meeting_id: this.meetingId,
      session_uid: this.sessionUid,
      format,
      sample_rate: this.sampleRate,
      channels: this.channels,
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
