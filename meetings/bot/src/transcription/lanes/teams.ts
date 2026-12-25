/**
 * The Teams lane: one mixed stream, split into per-speaker channels by the RTP contributing source each stretch of
 * audio carries, then transcribed like per-channel audio.
 */
import { TeamsCsrcGmeetPipeline, type TeamsCsrcGmeetPipelineOptions } from '@vexa/mixed-pipeline';
import { hotLaunch } from '../../hot/env.js';
import { orderedPairFromEnv } from '../../config/index.js';
import { CSRC_RESOLVED_INACTIVE_MS } from '../../capture/transport-edges.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { mixedLevels } from '../audio-levels.js';
import type { BotPipeline, HintCounters, Transcribe } from '../lane.js';
import { teamsToBotSegment } from '../segments.js';
import { boundedDispose, STOP_TRANSCRIBE_BUDGET_MS } from '../stop-budget.js';

/** Teams is still a mixed CAPTURE lane, but its transcription lane is a set of CSRC-owned
 * virtual channels feeding the shared GMeet window. Keep the construction seam injectable so the
 * bot adapter is provable without timers or Whisper while the real class stays independently
 * covered in @vexa/mixed-pipeline. */
export type TeamsTranscriber = Pick<
  TeamsCsrcGmeetPipeline,
  | 'feedMixedAudio'
  | 'recordTransportEvent'
  | 'recordHint'
  | 'recordCaption'
  | 'recordRosterName'
  | 'recordRosterCoverage'
  | 'dispose'
> & Partial<Pick<TeamsCsrcGmeetPipeline, 'missingRanges' | 'abandon' | 'audioLevels'>>;

export type TeamsTranscriberFactory = (options: TeamsCsrcGmeetPipelineOptions) => TeamsTranscriber;

/** The first and the longest wait before a refused window is sent again. */
const [STT_RETRY_BASE_MS, STT_RETRY_MAX_MS] = orderedPairFromEnv(process.env,
  ['BOT_TEAMS_STT_RETRY_BASE_MS', 5000], ['BOT_TEAMS_STT_RETRY_MAX_MS', 60_000]);

/** The Teams lane's window. It is not the Meet/Zoom lane and does not read BOT_SPEAKER_*: these are its own
 *  variables (hot settings group `teams`), and the defaults are what its window has always run with. */
const TEAMS_TUNING = {
  buffer: {
    minAudioDuration: Number(process.env.BOT_TEAMS_MIN_AUDIO_SEC || 2),
    submitInterval: Number(process.env.BOT_TEAMS_SUBMIT_INTERVAL_SEC || 2),
    confirmThreshold: Number(process.env.BOT_TEAMS_CONFIRM_THRESHOLD || 2),
    maxBufferDuration: Number(process.env.BOT_TEAMS_MAX_BUFFER_SEC || 30),
    idleTimeoutSec: Number(process.env.BOT_TEAMS_IDLE_TIMEOUT_SEC || 15),
  },
  persistTimeoutMs: Number(process.env.BOT_TEAMS_PERSIST_TIMEOUT_MS || 4000),
  onsetGapMs: Number(process.env.BOT_TEAMS_ONSET_GAP_MS || 1000),
  // The sensor says a source is quiet this long after its last sound.
  sourceQuietMs: CSRC_RESOLVED_INACTIVE_MS,
  sttRetryBaseMs: STT_RETRY_BASE_MS,
  sttRetryMaxMs: STT_RETRY_MAX_MS,
};

const TEAMS_WINDOW_ENV = {
  minAudioDuration: 'BOT_TEAMS_MIN_AUDIO_SEC', submitInterval: 'BOT_TEAMS_SUBMIT_INTERVAL_SEC',
  confirmThreshold: 'BOT_TEAMS_CONFIRM_THRESHOLD', maxBufferDuration: 'BOT_TEAMS_MAX_BUFFER_SEC',
  idleTimeoutSec: 'BOT_TEAMS_IDLE_TIMEOUT_SEC',
} as const;

/** What each language has of its own in the Teams window (hot/env.ts); empty unless a rollout says so. */
const TEAMS_BY_LANGUAGE = Object.fromEntries(Object.entries(hotLaunch.envByLanguage).map(([code, own]) =>
  [code, Object.fromEntries(Object.entries(TEAMS_WINDOW_ENV).filter(([, name]) => own[name]).map(([knob, name]) => [knob, Number(own[name])]))]));

/** Build the Teams-only CSRC virtual-channel lane. The shared GMeet-compatible buffer owns
 * cadence, prompt feedback, LocalAgreement and terminal fallback. This adapter owns only the bot
 * ports: mixed PCM/identity evidence in, transcript.v1 publish/retract out. */
export function createTeamsBotPipeline(
  transcribe: Transcribe,
  sink: TranscriptSink,
  onError?: (e: unknown) => void,
  createTranscriber: TeamsTranscriberFactory = (options) => new TeamsCsrcGmeetPipeline(options),
  onObservation?: (source: string, obs: Record<string, unknown>, tMs?: number) => void,
  selfName?: string,
  stopBudgetMs: number = STOP_TRANSCRIBE_BUDGET_MS,
  language?: () => string | undefined,
): BotPipeline {
  const hintCounters: HintCounters = { received: 0, matched: 0, missed: 0 };
  let refusedRows = 0;
  const reportError = onError ?? ((error: unknown) => console.error(`[bot] pipeline(teams-csrc): ${String(error)}`));

  const transcriber = createTranscriber({
    ...TEAMS_TUNING,
    ...(Object.keys(TEAMS_BY_LANGUAGE).length ? { buffer: { ...TEAMS_TUNING.buffer, byLanguage: TEAMS_BY_LANGUAGE, language } } : {}),
    transcribe: (pcm, prompt) => transcribe(pcm, prompt),
    // Give up a window inside the stop budget, so it is reported missing on the terminal event.
    finalPassMs: Math.max(0, stopBudgetMs - 5_000),
    selfName,
    onSegment: (segment) => {
      const task = !segment.completed && !segment.text.trim()
        ? sink.retract?.([segment.segmentId])
        : sink.publish(teamsToBotSegment(segment));
      void task?.catch(reportError);
    },
    onRejectedOwnership: (segment, intervals, misfit) => {
      refusedRows++;
      // Counts and the reason only: never the text or the speaker.
      console.warn(`[bot] teams transcript row refused: reason=${misfit.reason} over_ms=${Math.round(misfit.overMs)}`
        + ` words=${segment.text.trim().split(/\s+/).length} refused_rows=${refusedRows}`);
      try {
        onObservation?.('teams-csrc-ownership-rejected', { segment, intervals }, segment.endMs);
      } catch { /* diagnostics never break the transcript lane */ }
    },
    onError: reportError,
  });

  return {
    async start() { /* lane is ready synchronously and begins on its first routed frame */ },
    async stop(budgetMs?: number) {
      const ms = Math.min(stopBudgetMs, budgetMs ?? stopBudgetMs);
      await boundedDispose(() => transcriber.dispose(), ms, (reason) => transcriber.abandon?.(reason));
    },
    feedAudio() { /* Teams supplies one decoded mixed stream */ },
    feedMixedAudio: (pcm, tsMs) => transcriber.feedMixedAudio(pcm, tsMs),
    recordHint: (name, tMs, isEnd) => {
      hintCounters.received++;
      transcriber.recordHint(name, tMs, isEnd);
    },
    recordTransportEvent: (event) => transcriber.recordTransportEvent(event),
    recordCaptionName: (name, tMs) => transcriber.recordCaption(name, tMs),
    recordRosterName: (name, tMs) => transcriber.recordRosterName(name, tMs),
    recordRosterCoverage: (named, participants, tMs) => transcriber.recordRosterCoverage(named, participants, tMs),
    hintCounters,
    missingRanges: () => transcriber.missingRanges?.() ?? [],
    audioLevels: () => mixedLevels(transcriber.audioLevels?.()),
  };
}
