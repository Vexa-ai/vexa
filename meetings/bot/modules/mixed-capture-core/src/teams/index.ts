/**
 * The door of the Teams parts of the mixed lane: which streams to capture, and keeping the call on
 * a codec the browser decodes.
 */
export {
  selectTeamsMixStreams, mainAudioProvedSilent,
  TEAMS_MAIN_AUDIO_GRACE_MS, TEAMS_MAIN_AUDIO_SILENCE_MS, TEAMS_MAIN_AUDIO_ENERGY_RMS,
} from './main-audio.js';
export type {
  TeamsMixSelection, MainAudioAbsentObservation, MainAudioSilentObservation, StreamLike,
} from './main-audio.js';
export {
  installTeamsCodecGuard, teamsCodecGuardStats, isTeamsCallingConfigUrl, disableAudioWasmCodecs,
  rewriteTeamsConfigResponse,
} from './codec-guard.js';
export type { DisabledWasmCodec, TeamsCodecGuardStats, TeamsCodecGuardOptions } from './codec-guard.js';
export { startInboundCodecWatch, readInboundAudioCodecs, inboundAudioVerdict, describeInboundAudio } from './codec-watch.js';
export type {
  InboundAudioCodec, InboundAudioVerdict, InboundCodecObservation, InboundCodecWatchOptions,
} from './codec-watch.js';
