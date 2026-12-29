/**
 * The mixed lane (Jitsi): one combined stream, cut into speakers by a segmentation model and named from
 * time-windowed speaker hints.
 *
 * TODO(jitsi): transcribe Jitsi on one channel per participant, as Zoom, and drop the separation by a model.
 * It waits for proof on a live call that a remote track stays one participant's. Until then overlapping
 * speech and speaker names on Jitsi are expected to be weaker than they could be; this is not measured.
 */
import type {
  ChunkedTranscriber,
  ChunkSegment,
  ChunkedTranscriberCallbacks,
  HintKind,
  TurnSourceObservation,
} from '@vexa/mixed-pipeline';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { mixedLevels } from '../audio-levels.js';
import type { BotPipeline, HintCounters, Transcribe } from '../lane.js';
import { chunkToBotSegment } from '../segments.js';
import { createLaneStop, STOP_TRANSCRIBE_BUDGET_MS, type SttActivity } from '../stop-budget.js';

/** The mixed-lane transcriber seam — the REAL ChunkedTranscriber in production,
 *  injectable so an offline test observes exactly what reaches the transcriber
 *  (name, KIND, tMs) without the pyannote model load. */
export type MixedTranscriber =
  Pick<ChunkedTranscriber, 'feedAudio' | 'recordHint' | 'dispose'>
  & Partial<Pick<ChunkedTranscriber, 'recordTransportEvent' | 'recordCaption' | 'recordRosterName' | 'recordRosterCoverage' | 'missingRanges' | 'abandon' | 'audioLevels'>>;

export type MixedTranscriberFactory = (cb: ChunkedTranscriberCallbacks) => Promise<MixedTranscriber>;

/** A closing window that speech-to-text refused is sent again after this long, twice as long each further time,
 *  at most this many times. */
const STT_RETRY = {
  sttRetryBaseMs: Number(process.env.VEXA_MIXED_STT_RETRY_BASE_MS || 30_000),
  sttRetryMax: Number(process.env.VEXA_MIXED_STT_RETRY_MAX || 3),
};

/** Build the mixed-audio BotPipeline (Jitsi only) over @vexa/mixed-pipeline's ChunkedTranscriber.
 *  ChunkedTranscriber.create is async (it constructs the pyannote segmenter), so the transcriber
 *  is built on the first start()/feed; we lazily await it and queue nothing before it's ready
 *  (frames before create resolves are dropped — the model needs seconds to lock on regardless). */
export function createMixedBotPipeline(
  transcribe: Transcribe,
  sink: TranscriptSink,
  hintKind: HintKind,
  language: () => string | undefined,
  onError?: (e: unknown) => void,
  createTranscriber: MixedTranscriberFactory = async (cb) => {
    // Loaded here and not at the top: it brings the model's runtime, which the other platforms do not need.
    const { ChunkedTranscriber } = await import('@vexa/mixed-pipeline');
    return ChunkedTranscriber.create(cb);
  },
  onObservation?: (source: string, obs: Record<string, unknown>, tMs?: number) => void,
  selfName?: string,
  stopBudgetMs: number = STOP_TRANSCRIBE_BUDGET_MS,
  hintIsVerdict = false,
  stt?: SttActivity,
): BotPipeline {
  let transcriber: MixedTranscriber | null = null;
  let stopLane: ((budgetMs?: number) => Promise<void>) | undefined;
  let creating: Promise<MixedTranscriber> | null = null;
  const hintCounters: HintCounters = { received: 0, matched: 0, missed: 0 };

  const publish = (speaker: string, segs: ChunkSegment[], completed: boolean): void => {
    for (const c of segs) {
      void sink.publish(chunkToBotSegment(speaker, c, completed)).catch((e) => {
        (onError ?? ((err) => console.error(`[bot] pipeline(mixed): publish rejected: ${String(err)}`)))(e);
      });
    }
  };

  // The mixed lane's pending tail is a FULL-REPLACE block: the ChunkedTranscriber republishes the whole
  // surviving tail each pass, shrinking it as segments confirm (under NEW `turn:N:{seq}` ids) and emptying
  // it when the turn closes. The bot's egress is an append-only stream the terminal upserts by id, so a
  // pending id that DROPS OUT of the block is never removed → it lingers as a stale "unattached" draft
  // (and an over-read past the turn boundary re-appears when the next turn transcribes the same audio).
  // Diff the pending id set each pass and RETRACT the departed ids so the terminal + durable store drop
  // them, leaving only the clean confirmed segments. One turn is open at a time (the pump serializes), so
  // a single set tracks the whole lane.
  let pendingIds = new Set<string>();
  const reconcilePending = (pending: ChunkSegment[]): void => {
    const next = new Set(pending.map((c) => c.segmentId));
    const retracted: string[] = [];
    for (const id of pendingIds) if (!next.has(id)) retracted.push(id);
    pendingIds = next;
    if (retracted.length > 0 && sink.retract) {
      void sink.retract(retracted).catch((e) => {
        (onError ?? ((err) => console.error(`[bot] pipeline(mixed): retract rejected: ${String(err)}`)))(e);
      });
    }
  };

  const ensure = (): Promise<MixedTranscriber> => {
    if (transcriber) return Promise.resolve(transcriber);
    if (!creating) {
      creating = createTranscriber({
        transcribe,
        // ONE atomic bundle: newly-confirmed (persisted) + the surviving pending tail. Reconcile the
        // pending block FIRST so a draft that just confirmed (or dropped out) is retracted, not orphaned.
        publish: (speaker, confirmed, pending) => { publish(speaker, confirmed, true); reconcilePending(pending); publish(speaker, pending, false); },
        publishPending: (speaker, segments) => { reconcilePending(segments); publish(speaker, segments, false); },
        // The turn's pending is gone (moved to another name / tail emptied / turn closed) → retract it.
        clearPending: () => { reconcilePending([]); },
        rename: (_oldSpeaker, newSpeaker, segments) => publish(newSpeaker, segments, true),
        // Read on every turn: the transcriber holds this object by reference, so a reconfigure
        // reaches the segment stamp and the language-probability gate of the next turn.
        get language() { return language(); },
        onError,
        // C1 hop 4: the binder's instantaneous verdict per hint — a hint with no
        // overlapping turn increments `missed` (loudly, on the periodic counter line).
        onHintOutcome: (o) => { if (o.outcome === 'matched') hintCounters.matched++; else hintCounters.missed++; },
        // THE TRANSPORT SPINE. 'auto', never 'csrc': pyannote carries the meeting until the transport
        // speaks, the transport takes over when it does, and it hands back — mid-meeting, on the same
        // ring — if it goes silent under continuing speech.
        turnSource: 'auto',
        // Jitsi's hint is the server's voice verdict, not a tile that may light on noise (hintIsVerdictFor).
        hintIsVerdict,
        ...STT_RETRY,
        selfName,
        onObservation: (o: TurnSourceObservation) => {
          // A transcript cannot say which spine produced it, so the switch is DATA beside the
          // tape, not just a log line — otherwise a replay can never attribute what it measures.
          console.log(`[bot] pipeline(mixed): turn spine ${o.from} → ${o.to} (${o.reason})`);
          try { onObservation?.('mixed-turn-source', { ...o }, o.tMs); } catch { /* diagnostics never break the lane */ }
        },
      }).then((t) => { transcriber = t; return t; })
        // #593: DON'T cache a rejected create promise. The mixed lane's create() loads the pyannote
        // model (from_pretrained) — if that rejects (empty HF cache, no egress), leaving `creating`
        // as a stuck rejected promise makes every later start() reject too, so the non-fatal retry
        // in createLivePipeline could never succeed. Clear it on failure so a retry re-attempts the load.
        .catch((e) => { creating = null; throw e; });
    }
    return creating;
  };

  return {
    async start() { await ensure(); },
    async stop(budgetMs?: number) {
      const t = transcriber;
      if (!t) return;
      stopLane ??= createLaneStop(() => t.dispose(), stopBudgetMs, (reason) => t.abandon?.(reason), stt);
      await stopLane(budgetMs);
    },
    feedAudio() { /* not the mixed lane (mixed has no per-channel glow) */ },
    feedMixedAudio: (pcm, tsMs) => { transcriber?.feedAudio(pcm, tsMs); },
    // C1 hop 3 + C2: count the arrival, forward under the platform's TRUE kind.
    recordHint: (name, tMs, isEnd) => { hintCounters.received++; transcriber?.recordHint(name, hintKind, tMs, isEnd); },
    recordTransportEvent: (ev) => { transcriber?.recordTransportEvent?.(ev); },
    recordCaptionName: (name, tMs) => { transcriber?.recordCaption?.(name, tMs); },
    recordRosterName: (name, tMs) => { transcriber?.recordRosterName?.(name, tMs); },
    recordRosterCoverage: (named, participants, tMs) => { transcriber?.recordRosterCoverage?.(named, participants, tMs); },
    hintCounters,
    missingRanges: () => transcriber?.missingRanges?.() ?? [],
    audioLevels: () => mixedLevels(transcriber?.audioLevels?.()),
  };
}
