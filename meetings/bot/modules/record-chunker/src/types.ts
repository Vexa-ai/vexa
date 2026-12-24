/**
 * What a recording tap is to its host: something to start and stop, which hands over chunks.
 */

/** One chunk of the recording, in the `recording.v1` shape. */
export interface RecordingChunk {
  base64: string;
  /** Counts up from 0. */
  chunkSeq: number;
  /** True only on the last chunk, sent on stop. Its body is empty. */
  isFinal: boolean;
  mimeType: string;
  /** Set on every chunk recorded after the recorder was restarted: which part of the recording it
   *  belongs to. A part is a complete webm of its own (own header, timestamps from zero). */
  part?: RecordingPart;
  /** Set on the final chunk when no audio was being recorded at the end: since when, and why. */
  stopped?: Outage;
}

/** One restart of the recorder inside a recording. Times are epoch ms on the page's clock. */
export interface RecordingPart {
  /** Sequence number of the part's first chunk. */
  firstSeq: number;
  /** Zero of the part's own timeline: when its recorder started. */
  startedAtMs: number;
  /** When the audio before it stopped being recorded; the time up to `startedAtMs` is missing. */
  stoppedAtMs: number;
  /** What stopped it: `audio_context_error`, `audio_context_stalled`, `recorder_error`, ... */
  reason: string;
}

/** Since when nothing is being recorded (epoch ms), and why. */
export interface Outage { atMs: number; reason: string }

export interface RecordingTap {
  start(): Promise<void>;
  /** Resolves after the final chunk has been handed over. */
  stop(): Promise<void>;
}

export interface RecordingTapOptions {
  /** How often the recorder cuts a chunk, in ms. Default 15000. */
  timesliceMs?: number;
  /** Receives each chunk. A chunk for which it returns false or throws is lost; the receiver sees the gap
   *  by `chunkSeq`. */
  onChunk: (chunk: RecordingChunk) => Promise<boolean> | boolean;
  /** Called once when the recorder starts: second 0 of the recording. */
  onStarted?: () => void;
}
