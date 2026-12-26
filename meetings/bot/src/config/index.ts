/**
 * The door of `config/`: the bot's typed input, its lane tuning, and the contract shapes.
 * Other folders import from here, never from a file inside.
 */
export {
  type Platform,
  type TranscriptionTier,
  isMixedLanePlatform,
  isPerTrackLanePlatform,
  readsChatFirst,
  type VoiceNote,
  type Call,
  type OfficialSource,
  hintIsVerdictFor,
  type AutomaticLeave,
  type Invocation,
  InvocationError,
  parseInvocation,
  loadInvocation,
} from './config.js';
export {
  LANGUAGE_CODE,
  type LanguageSetting,
  type LanguageMode,
  modeOf,
  settingProblem,
} from './language-setting.js';
export {
  sttTimeoutMsFromEnv,
  sttBackPressureFromEnv, sttRequestTimingFromEnv,
  orderedPairFromEnv,
  DEFAULT_RECONFIRM_SEC,
  reconfirmSecFromEnv,
  sttBiasFromEnv,
  languageRecheckMsFromEnv,
  withLatencyProfile,
  speakerLaneConfig,
  speakerStreamConfigFromEnv,
} from './lane-tuning.js';
export {
  type BotStatus,
  type CompletionReason,
  type FailureStage,
  type LifecycleEvent,
  LIFECYCLE_TRANSITIONS,
  TERMINAL_STATUSES,
  isTerminal,
  canTransition,
  type Act,
  type ActAction,
  ACT_ACTIONS,
  actsChannel,
  meetingChannelId,
  parseAct,
  type Source,
  type TranscriptSegment,
} from './contracts.js';
