/**
 * The front door: everything a caller may import from this module.
 */
export type { MeetingEvent, AudioChunk, CaptureMeta, CaptureV1Sink } from './capture-v1.js';
export { tee } from './capture-v1.js';

export { encodeAudioFrame, decodeAudioFrame } from './audio-frame.js';
export { encodeEvent, decodeEvent } from './event-frame.js';
export { encodeRecordingChunk, decodeRecordingChunk } from './recording-chunk.js';
export type { RecordingFormat } from './recording-chunk.js';
