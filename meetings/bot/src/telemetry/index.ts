/**
 * The door of `telemetry/`: the optional tape of a session (captured signal, STT round-trips, the
 * bot's log, the transcript as published), its upload for offline replay, and the short log a
 * failed run sends with its last callback.
 */
export {
  createCaptureSignalRecorder, type CaptureSignalRecorder, type CaptureSignalSink, type RecorderOptions,
} from './recorder.js';
export { startBotLogSidecar } from './bot-log.js';
export { wrapTranscriptWithSnapshot } from './transcript-snapshot.js';
export { wrapTranscribeWithTap, type SttTapRecord } from './stt-tap.js';
export { uploadSignalTapes, type SignalUploadOptions, type TapeUploadSummary } from './upload.js';
export { failureLogsEnabled, launchSecrets, startBotLogRing } from './log-ring.js';
export { tapeFiles } from './parts.js';
export { createPartSender, type PartSender } from './part-sender.js';
export { resolveMaxTapeBytes } from './cap.js';
export { resolvePartBytes } from './rolling.js';
export { settleUrl } from './upload-transport.js';
