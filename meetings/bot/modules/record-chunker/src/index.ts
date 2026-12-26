/**
 * The front door: the recording tap that runs inside the meeting page.
 */
export { createRecordingTap } from "./tap.js";
export type { CreateRecordingTapOptions } from "./tap.js";

export { MediaRecorderChunker } from "./chunker.js";
export type { MediaRecorderChunkerOptions } from "./chunker.js";

export { playbackFailed, revivePlayback } from "./playback.js";

export type { RecordingChunk, RecordingPart, RecordingTap, RecordingTapOptions } from "./types.js";
