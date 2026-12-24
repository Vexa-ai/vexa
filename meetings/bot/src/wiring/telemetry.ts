/**
 * The optional recording of a session for offline replay: the raw captured signal, the bot's own log beside it, and
 * the transcript a viewer was left with. And the log lines kept in memory for a failed meeting's report.
 *
 * Recording is on when the invocation says `captureSignalEnabled`, or with `VEXA_CAPTURE_SIGNAL=1` when it says
 * nothing. Off, nothing is wrapped and the capture path is unchanged.
 */
import { isMixedLanePlatform, type Invocation, type TranscriptSegment } from '../config/index.js';
import type { TelemetrySink, TranscriptSink } from '../orchestrator/ports.js';
import {
  createCaptureSignalRecorder, failureLogsEnabled, launchSecrets, startBotLogRing, startBotLogSidecar,
  uploadSignalTapes, wrapTranscribeWithTap, wrapTranscriptWithSnapshot, type CaptureSignalRecorder,
} from '../telemetry/index.js';
import type { Transcribe } from '../transcription/index.js';

type LogRing = ReturnType<typeof startBotLogRing>;

export interface Telemetry {
  /** Where capture stores the raw signal; undefined when nothing is recorded. */
  sink?: TelemetrySink;
  /** The transcript sink the lanes publish to: the live one, folded into a snapshot when recording. */
  transcript: TranscriptSink;
  /** `transcribe`, with every request written beside the tape when recording. */
  tapTranscribe(transcribe: Transcribe): Transcribe;
  /** Record one observation. Never disturbs the meeting. */
  observe(source: string, observation: Record<string, unknown>, opts?: { lane?: 'gmeet' | 'mixed'; tMs?: number }): void;
  /** The last lines of the bot's own log, for a `failed` report. */
  logTail(): string[] | undefined;
  /** Close the tape, write the transcript snapshot, stop the logs, then upload: in that order, because the upload
   *  reads the directory, and before the process exits, because the container's disk goes with it. */
  close(): Promise<void>;
}

/** The bot's own lines, kept in memory. Started before everything else: the lines that explain a failed join come
 *  first. */
export function startLogRing(inv: Invocation, env: NodeJS.ProcessEnv): LogRing | undefined {
  return failureLogsEnabled(env) ? startBotLogRing({ secrets: launchSecrets(inv) }) : undefined;
}

export function wireTelemetry(
  inv: Invocation,
  env: NodeJS.ProcessEnv,
  live: TranscriptSink,
  logRing: LogRing | undefined,
): Telemetry {
  const recorder: CaptureSignalRecorder | null =
    (inv.captureSignalEnabled ?? env.VEXA_CAPTURE_SIGNAL === '1') ? createCaptureSignalRecorder(inv) : null;
  if (recorder) console.log(`[bot] capture-signal recording → ${recorder.path}`);
  const botLog = recorder ? startBotLogSidecar(recorder.botlogPath) : null;
  // Every reader folds the transcript (upsert by segment id, delete on retract); the result is stored once, at the end.
  const snapshot = recorder
    ? wrapTranscriptWithSnapshot<TranscriptSegment, TranscriptSink>(live, recorder.transcriptPath) : null;
  const platformLane = isMixedLanePlatform(inv.platform) ? 'mixed' : 'gmeet';

  return {
    sink: recorder?.sink,
    transcript: snapshot ?? live,
    tapTranscribe: (transcribe) => (recorder ? wrapTranscribeWithTap(transcribe, recorder.path) : transcribe),
    observe(source, observation, { lane = platformLane, tMs } = {}) {
      try {
        recorder?.sink.captureObservation?.({ type: 'observation', t: tMs ?? Date.now(), source, lane, observation });
      } catch { /* an observation must never disturb the meeting */ }
    },
    logTail: () => logRing?.tail(),
    async close() {
      await recorder?.close().catch(() => { /* best-effort */ });
      await snapshot?.writeSnapshot().catch(() => { /* best-effort */ });
      // Each log tap wraps the console method it found, so the last one started is the first released.
      botLog?.stop();
      logRing?.stop();
      // Never throws. One attempt with its own timeout, so a slow object store cannot outlast the stop grace.
      await uploadSignalTapes(recorder, { inv });
    },
  };
}
