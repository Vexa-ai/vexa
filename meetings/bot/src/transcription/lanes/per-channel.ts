/**
 * The per-channel lane (Google Meet, Zoom, Nextcloud Talk, a call): each channel is one speaker, named when the turn
 * starts.
 */
import { createGmeetPipeline, formatCoverage, type SpeakerStreamManagerConfig } from '@vexa/gmeet-pipeline';
import { languageRecheckMsFromEnv } from '../../config/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import type { BotPipeline, Transcribe } from '../lane.js';
import { laneSink } from '../segments.js';
import { createLaneStop, STOP_TRANSCRIBE_BUDGET_MS, type SttActivity } from '../stop-budget.js';

/** Build the gmeet (per-channel) BotPipeline. The lane is lazy — it begins on the first fed
 *  frame (post-admission), so start() is a no-op and stop() disposes (flush every turn → finalize). */
export function createGmeetBotPipeline(
  transcribe: Transcribe,
  sink: TranscriptSink,
  config?: SpeakerStreamManagerConfig,
  onError?: (e: unknown) => void,
  onsetGapMs?: number,
  stopBudgetMs: number = STOP_TRANSCRIBE_BUDGET_MS,
  reconfirmSec = 0,
  channelKey?: (channel: number) => string,
  stt?: SttActivity,
): BotPipeline {
  // Progress → the meeting's feed: a viewer sees "catching up (Ns behind)" while transcription is
  // behind capture, and "finishing" while the final pass runs after stop.
  let finishing = false;
  const report = (p: { backlog_s: number; silence_s: number | null }) => {
    void sink.progress?.({ backlog_s: p.backlog_s, silence_s: p.silence_s, finishing })
      .catch((e) => (onError ?? (() => {}))(e));
  };
  const lane = createGmeetPipeline({
    transcribe, sink: laneSink(sink, onError), config, onError, onsetGapMs, reconfirmSec,
    // A channel with an identity of its own was not named by the page's speaking indicator.
    ...(channelKey ? { channelKey, speakerSource: null } : {}),
    languageRecheckMs: languageRecheckMsFromEnv(),
    // Under overload a reconfirmation waits; it must still end inside the stop budget.
    reconfirmHoldMs: Math.min(15_000, Math.max(1_000, stopBudgetMs - 10_000)),
    // A refused window is sent again until the stop budget is spent; `abandon` then records what is left.
    finalPassMs: stopBudgetMs,
    onProgress: sink.progress ? (p) => report(p) : undefined,
  });
  const stopLane = createLaneStop(() => lane.dispose(), stopBudgetMs, () => lane.abandon(), stt);
  return {
    async start() { /* lane is lazy — begins on the first fed frame */ },
    async stop(budgetMs?: number) {
      finishing = true;
      const now = lane.progress();
      report({ backlog_s: now.backlogSec, silence_s: now.silentForSec < 0 ? null : now.silentForSec });
      await stopLane(budgetMs);
      finishing = false;
    },
    feedAudio: (channel, glowName, pcm, tsMs) => lane.feedAudio(channel, glowName, pcm, tsMs),
    forget: (channel) => lane.forget(channel),
    feedMixedAudio() { /* not the gmeet lane */ },
    recordHint() { /* not the gmeet lane */ },
    missingRanges: () => lane.missingRanges(),
    coverageLine: () => formatCoverage(lane.coverage()),
    audioLevels: () => {
      const c = lane.coverage();
      return { activeRmsP50: c.activeRmsP50, activeRmsP10: c.activeRmsP10, overSilenceSec: c.overSilenceSec, lanes: lane.laneLevels() };
    },
  };
}
