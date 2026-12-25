/**
 * The call's room as a port: who joined, who left, and each participant's audio.
 * The real room is LiveKit (`adapters/livekit-room.ts`); a test passes a stand-in.
 */

export interface CallRoom {
  /** Join the room. Participants already in the room are reported as joins. */
  connect(handlers: CallRoomHandlers): Promise<void>;
  disconnect(): Promise<void>;
}

export interface CallRoomHandlers {
  participantJoined(p: CallParticipant): void;
  participantLeft(p: CallParticipant): void;
  /** A participant asked for their words not to be transcribed (`out`), or to be again. Told before their first
   *  frame when they joined so. */
  participantChose(p: CallParticipant, out: boolean): void;
  /** One frame of a participant's microphone, or of the sound of a screen they share. */
  audio(p: CallParticipant, frame: CallAudioFrame): void;
  /** The room is gone: deleted, or the connection is lost for good. */
  disconnected(reason: string): void;
}

export interface CallParticipant {
  /** Stable for the whole call. */
  identity: string;
  /** What the transcript calls them. */
  name?: string;
  /** On leaving only: they pressed Leave (`leave`) or the connection was lost (`lost`). */
  left?: 'leave' | 'lost';
  /** On audio only: which of their tracks. Absent means the microphone. */
  source?: 'microphone' | 'screen_share_audio';
}

/** Interleaved Int16 samples at `sampleRate`, `channels` channels. */
export interface CallAudioFrame {
  data: Int16Array;
  sampleRate: number;
  channels: number;
}
