/**
 * Picks the transcription lane for the meeting's platform and wires speech-to-text and the transcript sink into it.
 *
 * The lanes themselves (turn gating, confirmation, naming) live in their own packages; nothing about them is rebuilt
 * here.
 */
import type { SpeakerStreamManagerConfig } from '@vexa/gmeet-pipeline';
import type { HintKind } from '@vexa/mixed-pipeline';
import {
  hintIsVerdictFor, isMixedLanePlatform, isPerTrackLanePlatform, reconfirmSecFromEnv, sttRequestTimingFromEnv,
  type Invocation, type Platform,
} from '../config/index.js';
import type { TranscriptSink } from '../orchestrator/ports.js';
import type { SourceSound } from '../sources/port.js';
import type { BotPipeline, Transcribe } from './lane.js';
import { pinnedLanguage, type LanguageControl } from './language.js';
import { createGmeetBotPipeline } from './lanes/per-channel.js';
import { createTeamsBotPipeline, type TeamsTranscriberFactory } from './lanes/teams.js';
import { createMixedBotPipeline, type MixedTranscriberFactory } from './lanes/mixed.js';
import { STOP_DELIVER_BUDGET_MS, STOP_TRANSCRIBE_BUDGET_MS, SttActivity } from './stop-budget.js';
import { createTranscribe, hearsQuietVoice, languageControlFrom } from './stt.js';

/** Each platform's TRUE hint kind — the binder's lag correction is per-kind
 *  (cluster-name-binder KIND_LAG_MS), so the label must survive the bot's wiring:
 *  Teams' voice-level outline is 'dom-outline'; Zoom's active-speaker DOM poll and
 *  jitsi's dominant-speaker signal ride 'dom-active'. Bound once at wiring time —
 *  the page-side watcher and the transcriber never renegotiate it. */
export function hintKindForPlatform(platform: Platform | string): HintKind {
  return platform === 'teams' ? 'dom-outline' : 'dom-active';
}

/** A per-track (Zoom) channel carries one participant, so its turn gap only decides when a stretch
 *  of speech is finalized. A starved page loses capture callbacks for 1–2 s inside speech; a 2 s gap
 *  keeps such a stretch whole. Google Meet keeps the lane default (channels rotate between people). */
export const PER_TRACK_ONSET_GAP_MS = Number(process.env.VEXA_PER_TRACK_ONSET_GAP_MS || 2000);

/** The per-channel lane's turn-onset gap: a source's channel is one person's, so it has the per-track gap; for a page
 *  the platform decides, and undefined keeps the lane default. */
export function perChannelOnsetGapMs(platform: Platform | string, sound?: SourceSound): number | undefined {
  if (sound) return PER_TRACK_ONSET_GAP_MS;
  // A call's track reaches the listener with no page between, so a second of silence is a pause between
  // sentences: joined into one stretch, a quiet sentence is lost beside a loud one.
  return isPerTrackLanePlatform(platform) ? PER_TRACK_ONSET_GAP_MS : undefined;
}

/** The per-channel lane's tuning for one platform. Per-track capture (Zoom) stamps each frame at
 *  capture-callback time (#1774), so on a starved page consecutive frames are spaced wider than the
 *  audio they carry; the lane is told so and measures input gaps frame to frame. A source stamps each
 *  frame with its true start and may leave out silence, so its gaps are read the same way. */
export function perChannelLaneConfig(
  platform: Platform | string,
  config?: SpeakerStreamManagerConfig,
  sound?: SourceSound,
): SpeakerStreamManagerConfig | undefined {
  if (sound) return { ...config, callbackStampedFrames: true };
  if (hearsQuietVoice(platform)) return { quietVoice: true, ...config };
  return isPerTrackLanePlatform(platform) ? { ...config, callbackStampedFrames: true } : config;
}

/**
 * The composition-root factory: pick the lane on platform and wire stt + sink. Three engines:
 *   • PER-CHANNEL (@vexa/gmeet-pipeline) — overlap-safe, name-at-onset. Google Meet (per-<audio>
 *     channels) AND Zoom (per-WebRTC-track channels, confirmed multi-stream + stable; named
 *     page-side by the track→name resolver). A track = one speaker, so overlap is separated by the
 *     tracks themselves — no pyannote, no cluster naming.
 *   • CSRC/GMeet (createTeamsBotPipeline) — Teams, whose one mixed track carries RTP
 *     contributing-source (CSRC) virtual channels; each CSRC is a per-speaker channel over the
 *     shared GMeet window, so Teams gets per-channel overlap safety without per-track streams.
 *   • MIXED (@vexa/mixed-pipeline) — pyannote cut + time-windowed hint naming. Jitsi only, whose
 *     per-track topology is NOT yet witnessed live. It flips to per-channel once
 *     isPerTrackLanePlatform includes it.
 */
export function createBotPipeline(
  inv: Invocation,
  sink: TranscriptSink,
  opts: {
    transcribe?: Transcribe;
    config?: SpeakerStreamManagerConfig;
    onError?: (e: unknown) => void;
    /** Mixed-lane transcriber seam — the real ChunkedTranscriber unless a test injects an observer
     *  (pins what reaches the transcriber: name, kind, tMs). Only consulted on the mixed lane. */
    createMixedTranscriber?: MixedTranscriberFactory;
    /** Teams-only CSRC/GMeet lane construction seam. It is separate from the legacy mixed factory
     * so a test cannot accidentally prove Pyannote while production selects virtual channels. */
    createTeamsTranscriber?: TeamsTranscriberFactory;
    /** Where the lane's own typed observations go (the turn-spine switch). Wired at the
     *  composition root to the capture-signal recorder's observations sidecar. */
    onObservation?: (source: string, obs: Record<string, unknown>, tMs?: number) => void;
    /** The live transcription-language setting (reconfigure acts apply to it). Seeded from the
     *  invocation when absent. */
    languageControl?: LanguageControl;
    /** How long a stop waits for the lane with nothing on its way from the speech service, and the most a
     *  termination signal's budget gives it, before what is still owed is recorded as missing. Default
     *  STOP_TRANSCRIBE_BUDGET_MS. */
    stopBudgetMs?: number;
    /** Show fast, then reconfirm (per-channel lane): seconds of speech a reconfirmation covers at
     *  most. Default `reconfirmSecFromEnv()` (BOT_TRANSCRIPT_RECONFIRM_SEC, 10; 0 = off). */
    reconfirmSec?: number;
    /** Per-channel lane: the participant identity behind a channel, carried in `speaker_key`. Given
     *  by a backend whose channels have one (meeting-backend.ts); absent for page channels. */
    channelKey?: (channel: number) => string;
    /** How the sound comes when no page captures it (sources/port.ts). It alone then picks the lane and its
     *  timing; the platform's name decides only for page capture. */
    sound?: SourceSound;
  } = {},
): BotPipeline {
  const lane = createLane(inv, sink, opts);
  const stopLane = lane.stop.bind(lane);
  // A stop with a budget leaves the last part of it to delivery.
  lane.stop = async (budgetMs?: number) => {
    const deliverMs = budgetMs === undefined ? STOP_DELIVER_BUDGET_MS : Math.min(STOP_DELIVER_BUDGET_MS, budgetMs);
    try { await stopLane(budgetMs === undefined ? undefined : budgetMs - deliverMs); }
    finally { await sink.settle?.(deliverMs); }
  };
  return lane;
}

function createLane(
  inv: Invocation, sink: TranscriptSink, opts: NonNullable<Parameters<typeof createBotPipeline>[2]>,
): BotPipeline {
  const stopBudgetMs = opts.stopBudgetMs ?? STOP_TRANSCRIBE_BUDGET_MS;
  const languageControl = opts.languageControl ?? languageControlFrom(inv);
  // What the speech service does decides how long a stop with no termination signal waits for the words owed.
  const stt = new SttActivity(sttRequestTimingFromEnv(process.env, () => { /* said where the client is made */ }).requestTimeoutMs);
  const transcribe = stt.watch(opts.transcribe ?? createTranscribe(inv, languageControl));
  if (inv.platform === 'teams' && !opts.sound) {
    return createTeamsBotPipeline(
      transcribe, sink, opts.onError, opts.createTeamsTranscriber, opts.onObservation, inv.botName, stopBudgetMs,
      () => pinnedLanguage(languageControl.get()), stt,
    );
  }
  // Zoom rides the per-channel (gmeet) lane per-track; Jitsi remains on the legacy mixed
  // segmenter (Teams returned above via its CSRC/GMeet lane).
  const mix = opts.sound === 'mix';
  if (mix || (!opts.sound && isMixedLanePlatform(inv.platform) && !isPerTrackLanePlatform(inv.platform))) {
    return createMixedBotPipeline(
      transcribe, sink, mix ? 'dom-active' : hintKindForPlatform(inv.platform),
      () => pinnedLanguage(languageControl.get()), opts.onError, opts.createMixedTranscriber, opts.onObservation,
      inv.botName, stopBudgetMs, !mix && hintIsVerdictFor(inv.platform), stt,
    );
  }
  return createGmeetBotPipeline(
    transcribe, sink, perChannelLaneConfig(inv.platform, opts.config?.byLanguage
      ? { ...opts.config, language: () => pinnedLanguage(languageControl.get()) } : opts.config, opts.sound), opts.onError,
    perChannelOnsetGapMs(inv.platform, opts.sound),
    stopBudgetMs, opts.reconfirmSec ?? reconfirmSecFromEnv(), opts.channelKey, stt,
  );
}
