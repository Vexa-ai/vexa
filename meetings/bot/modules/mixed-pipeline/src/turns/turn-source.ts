/**
 * What a turn source is: something that says where a turn starts and where it ends in one mixed
 * stream. The lane does not care whether that was inferred from the waveform or observed on the
 * transport. Types only.
 *
 * The overlap rule every source keeps: when two people are audible at once their voices are in
 * the same samples and no cut separates them. Such a span is its own contested turn with no
 * track, never merged into either speaker.
 */

/** One transition the transport reported. Described here structurally, so this module does not
 *  depend on the capture module. */
export interface TransportEvent {
  /** The contributing-source id: stable per source for the life of the stream. */
  csrc: number;
  active: boolean;
  /** Epoch ms, the same clock as the audio frames' timestamps. */
  tMs: number;
  audioLevel?: number;
}

/** Why a turn ended. It decides the trailing context sent to speech-to-text. */
export type TurnCloseReason =
  | 'speaker-change'      // model: one speaker to another
  | 'overlap-edge'        // model: overlap began or ended
  | 'silence'             // model: speaker to silence
  | 'transport-inactive'  // transport: the source stopped contributing
  | 'contest-edge'        // transport: concurrency began or ended
  | 'dispose';            // teardown, or authority moved to the other source

export interface TurnOpenedEvent {
  t0: number;
  /** The transport's id for this turn's speaker. Absent: no single source owns the span. */
  trackId?: string;
  contested?: boolean;
}

/** The open turn's live edge moved: audio up to `tMs` belongs to it and no further. */
export interface TurnGrownEvent { tMs: number; trackId?: string }

export interface TurnClosedEvent {
  t0: number;
  t1: number;
  trackId?: string;
  contested?: boolean;
  /** Every track audible at any point inside the span. */
  tracks?: string[];
  reason: TurnCloseReason;
}

export interface TurnSourceCallbacks {
  turnOpened(ev: TurnOpenedEvent): void;
  turnGrown?(ev: TurnGrownEvent): void;
  turnClosed(ev: TurnClosedEvent): void;
}

export interface TurnSourceHealth {
  kind: string;
  /** Opens and closes this source produced. */
  edges: number;
  /** Transport only: transitions consumed, contested turns, distinct tracks seen. */
  transitions?: number;
  contested?: number;
  tracks?: number;
}

export interface TurnSource {
  readonly kind: 'pyannote' | 'csrc';
  /** One frame of the mix. The model source reads it; the transport source uses it as a clock. */
  onAudio?(pcm: Float32Array, tsMs: number): void;
  onTransportEvent?(ev: TransportEvent): void;
  /** Close whatever is open, at `tMs`. */
  flush(tMs: number): void;
  /** Resolves once the source has no work in flight. A replay waits on it; production never does,
   *  so a slow model cannot back up capture. */
  settled?(): Promise<void>;
  reset(): void;
  health(): TurnSourceHealth;
}

/** The cut source the model presents: frames in, boundaries out through the sink it was built with. */
export interface BoundarySource {
  appendFrame(pcm: Float32Array, tsMs: number): Promise<unknown>;
  reset(): void;
}

/** One boundary the segmentation model found. */
export interface BoundaryEvent {
  /** Audio time of the boundary, ms. */
  tMs: number;
  kind: 'silence→speaker' | 'speaker→speaker' | 'speaker→silence' | 'overlap-onset' | 'overlap-offset';
  /** Confidence of the frame just after the boundary. */
  confidence: number;
}
