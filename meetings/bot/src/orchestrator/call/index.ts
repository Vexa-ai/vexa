/**
 * The door of `call/`: a Vexa call, where the bot is a hidden listener in a LiveKit room and every
 * participant's audio track is its own transcript channel.
 */
export {
  type CallRoom, type CallRoomHandlers, type CallParticipant, type CallAudioFrame,
} from './room.js';
export { DIGITAL_SILENCE_PEAK, isDigitalSilence, toMono16k } from './audio.js';
export {
  type CallSource, type CallSourceOptions, type SpeakerStats,
  SHARED_SCREEN_SUFFIX, LEAVE_GRACE_MS, createCallSource,
} from './source.js';
export { createCallJoinDriver, createCallPipeline, callMaxActiveMs } from './session.js';
