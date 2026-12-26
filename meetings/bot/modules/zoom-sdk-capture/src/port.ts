/**
 * What the host must supply for SDK capture: a port that delivers the native runtime's frames
 * and events, and starts and stops its audio subscription.
 */

/** One audio stream per participant, or the meeting as one mix. */
export type CaptureMode = 'per-participant' | 'mixed';

/** One block of signed 16-bit little-endian mono PCM at 32 or 48 kHz. */
export interface SdkAudioFrame {
  kind: 'audio';
  pcm: Uint8Array;
  sampleRate: number;
  channels: number;
  /** When the SDK delivered the frame (ms), carried from the native callback unchanged. */
  ts: number;
  /** The SDK's id of the participant. */
  userId: number;
  speakerName?: string;
  /** True for the local participant's own audio. */
  isSelf?: boolean;
  mode: CaptureMode;
}

export type SdkCaptureEvent =
  | SdkAudioFrame
  | { kind: 'capture-state'; state: string }
  | { kind: 'capture-failure'; code: string };

export interface SdkCapturePort {
  /** Deliver every event to `listener`; returns the call that ends delivery. */
  subscribe(listener: (event: SdkCaptureEvent) => void): () => void;
  /** Resolves once the SDK has recording permission and the audio subscription is on. */
  startCapture(mode: CaptureMode): Promise<void>;
  stopCapture(): Promise<void>;
}
