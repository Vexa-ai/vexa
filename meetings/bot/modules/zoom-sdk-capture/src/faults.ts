/**
 * Every reason SDK capture can stop, in one place. The native runtime's own failure codes pass
 * through beside these unchanged.
 */
export type SdkCaptureFault =
  | 'unsupported_sample_rate'   // a frame at a rate other than 32 or 48 kHz
  | 'invalid_pcm'               // a block with an odd number of bytes
  | 'invalid_audio_frame'       // not mono, or no usable time or participant id
  | 'sample_rate_changed'       // a participant's rate changed mid-stream
  | 'too_many_tracks'           // more participants than channels
  | 'no_audio'                  // no frame arrived after start
  | 'audio_stalled'             // frames stopped arriving
  | 'capture_already_started';  // start() called twice, or after stop()
