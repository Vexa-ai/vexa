/**
 * The door of @vexa/recording: everything a host may import. Contract: recording.v1.
 */

// Acquire: the bot's display and the meeting's sound as live HLS. (Sound alone is taken in the meeting
// page, by @vexa/record-chunker.)
export { RecordingCaptureService, captureArgs } from "./acquire/recording-capture";
export type { RecordingCaptureOptions } from "./acquire/recording-capture";
export { videoEncoderArgs } from "./acquire/video-encoder";

// Deliver: upload to the receiver
export { RecordingService } from "./deliver/recording-service";
export type { RecordingContinuity } from "./deliver/recording-service";

// Assemble: the master file from chunks (used where there is no Meeting API, e.g. the desktop)
export { buildRecordingMaster } from "./recording-codec";
export { createRecordingAssembler } from "./recording-assembler";
export type { RecordingAssembler, RecordingAssemblerOptions, RecordingMaster, RecordingMasterFormat } from "./recording-assembler";

// The host replaces the loggers
export { setLoggers } from "./log";
