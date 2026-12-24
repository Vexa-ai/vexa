/**
 * The optional recording of a session for offline replay: the raw captured signal, the bot's own log beside it, and
 * the transcript a viewer was left with. And the log lines kept in memory for a failed meeting's report.
 *
 * Recording is on when the invocation says `captureSignalEnabled`, or with `VEXA_CAPTURE_SIGNAL=1` when it says
 * nothing. Off, nothing is wrapped and the capture path is unchanged.
 */
import { rm } from 'node:fs/promises';
import { isMixedLanePlatform, type Invocation, type TranscriptSegment } from '../config/index.js';
import type { TelemetrySink, TranscriptSink } from '../orchestrator/ports.js';
import {
  createCaptureSignalRecorder, createPartSender, failureLogsEnabled, tapeFiles, launchSecrets, resolveMaxTapeBytes, resolvePartBytes,
  startBotLogRing, startBotLogSidecar, uploadSignalTapes, settleUrl, wrapTranscribeWithTap, wrapTranscriptWithSnapshot,
  type CaptureSignalRecorder, type PartSender,
} from '../telemetry/index.js';
import type { RefusalGate } from '../refusal/gate.js';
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
  /** Nothing of the tape is sent while this gate is not open. When it closes, what was sent already is deleted on the
   *  server; when it is not open at the end, the tape is deleted instead of uploaded. `canSayNo` is false where nothing
   *  can close it in the middle of the meeting: the server then keeps the parts of a bot that died. */
  dropTapeUnlessOpen(gate: Pick<RefusalGate, 'state' | 'onRefusal'>, canSayNo?: boolean): void;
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
  let refused = (): boolean => false;
  let mayStillSayNo = true;
  let sender: PartSender | undefined;
  // In parts only where they can also be taken back.
  const partBytes = resolvePartBytes(env.VEXA_CAPTURE_SIGNAL_PART_BYTES, resolveMaxTapeBytes(env.VEXA_CAPTURE_SIGNAL_MAX_BYTES));
  const settleAt = settleUrl(inv.recordingUploadUrl);
  const cut = partBytes && settleAt ? { partBytes, onPart: (p: Parameters<PartSender['add']>[0]) => sender?.add(p) } : undefined;
  const recorder: CaptureSignalRecorder | null =
    (inv.captureSignalEnabled ?? env.VEXA_CAPTURE_SIGNAL === '1') ? createCaptureSignalRecorder(inv, { cut }) : null;
  // Also where the copy goes whole: a no while it goes has to reach the server.
  if (recorder && settleAt) {
    sender = createPartSender({
      inv, url: inv.recordingUploadUrl!, settleUrl: settleAt, tapePath: recorder.path,
      mayLeave: () => !refused(), canSayNo: () => mayStillSayNo, released: (bytes) => recorder.release(bytes),
    });
  }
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
    dropTapeUnlessOpen(gate, canSayNo = true) {
      mayStillSayNo = canSayNo;
      refused = () => gate.state !== 'open';
      // One person being left out is a refusal too, and leaves the gate open; no tape runs beside that.
      if (sender) gate.onRefusal(() => { if (gate.state === 'closed') sender?.withdraw(); });
    },
    async close() {
      if (refused()) sender?.withdraw();
      await recorder?.close().catch(() => { /* best-effort */ });
      await snapshot?.writeSnapshot().catch(() => { /* best-effort */ });
      // Each log tap wraps the console method it found, so the last one started is the first released.
      botLog?.stop();
      logRing?.stop();
      const sent = await sender?.finish();
      // The meeting may still say no while the last files go.
      const dropped = async (): Promise<boolean> => {
        if (!recorder || !refused()) return false;
        console.log('[bot] capture-signal: the meeting was not told, or said no; its tape is not kept');
        await Promise.all(tapeFiles(recorder.path).map((f) => rm(f, { force: true })
          .catch((e) => console.error(`[bot] capture-signal: a tape file was not deleted: ${String(e)}`))));
        await sender?.finish();
        return true;
      };
      if (await dropped()) return;
      if (sent?.parts) await recorder?.tellParts(sent);
      // Never throws. One attempt with its own timeout, so a slow object store cannot outlast the stop grace.
      if (sender) await sender.rest((stopped) => uploadSignalTapes(recorder, { inv, stopped }));
      else await uploadSignalTapes(recorder, { inv });
      if (await dropped()) return;
      await sender?.keep();
      await dropped();      // a no while the last word was on its way
    },
  };
}
