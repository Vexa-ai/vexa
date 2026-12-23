/**
 * What crosses from capture to the pipeline: an audio chunk, a meeting event, and the sink that
 * takes both. Every `ts` is the time of capture, set at the source and never replaced.
 */

/** One piece of audio on one channel. */
export interface AudioChunk {
  /** Id derived from the channel, e.g. "spk-3". Not on the wire. */
  speakerId: string;
  /** The channel: the raw track index, or 999 for the one mixed channel. */
  speakerIndex: number;
  /** 16 kHz mono PCM. */
  samples: Float32Array;
  /** Capture time, epoch ms. */
  ts: number;
  /** The speaker's name when the source knows it. Empty: the pipeline works it out later. */
  speakerName?: string;
}

/** Something that happened in the meeting, without audio: chat, lifecycle, who is speaking. */
export interface MeetingEvent {
  kind: 'speaker-joined' | 'speaker-left' | 'active-speaker' | 'caption'
      | 'segment' | 'lifecycle' | 'track-lock' | 'chat';
  /** Capture time, epoch ms. */
  ts: number;
  /** The active speaker's name, or a chat sender's display name. */
  speaker?: string;
  /** Caption, segment or chat text. */
  text?: string;
  /** For active-speaker: {hint: 'dom-active' | 'dom-outline' | 'caption', isEnd, index}. */
  detail?: Record<string, unknown>;
}

/** What is known about a capture as a whole. `topology` selects how the pipeline names speakers. */
export interface CaptureMeta {
  platform?: string;
  nativeMeetingId?: string | number;
  language?: string | null;
  topology?: 'per-participant' | 'mixed';
  sampleRate?: number;
}

/** Where captured audio and events go. The pipeline is one; a recorder is another. */
export interface CaptureV1Sink {
  audioChunk(chunk: AudioChunk): void;
  event(ev: MeetingEvent): void;
  finalize(): void | Promise<void>;
}

/** One sink that passes everything to several. A sink that throws does not stop the others. */
export function tee(...sinks: (CaptureV1Sink | null | undefined)[]): CaptureV1Sink {
  const live = sinks.filter(Boolean) as CaptureV1Sink[];
  return {
    audioChunk: (c) => { for (const s of live) try { s.audioChunk(c); } catch { /* */ } },
    event: (e) => { for (const s of live) try { s.event(e); } catch { /* */ } },
    finalize: async () => { for (const s of live) try { await s.finalize(); } catch { /* */ } },
  };
}
