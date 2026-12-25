/**
 * A transcription lane that keeps nothing across a refusal.
 *
 * A lane holds the last sound of every channel, words it has not confirmed and the text it goes on from. None of it is
 * marked with a person well enough to take one person out, so at each refusal the whole lane is replaced: the old one
 * can neither send nor publish any more, what it showed as unfinished is withdrawn, and a new one starts empty. The
 * others lose what they were saying at that moment.
 */
import type { TranscriptSink } from '../orchestrator/ports.js';
import type { BotPipeline } from '../transcription/index.js';
import type { RefusalGate } from './gate.js';

/** Make a lane that publishes to `sink`, and sends nothing once `alive` says no. */
export type MakeLane = (sink: TranscriptSink, alive: () => boolean) => BotPipeline;

interface Held { lane: BotPipeline; end(): void }

export function laneThatForgets(
  make: MakeLane, sink: TranscriptSink, gate: Pick<RefusalGate, 'onRefusal' | 'isOut'>, onError: (e: unknown) => void,
): BotPipeline {
  let started = false;
  const ended: BotPipeline[] = [];
  const endings: Promise<unknown>[] = [];

  function fresh(): Held {
    let alive = true;
    const unfinished = new Set<string>();
    const own: TranscriptSink = {
      async publish(segment) {
        if (!alive) return;
        if (segment.completed) unfinished.delete(segment.segment_id); else unfinished.add(segment.segment_id);
        await sink.publish(segment);
      },
      async retract(ids) {
        if (!alive) return;
        for (const id of ids) unfinished.delete(id);
        await sink.retract?.(ids);
      },
      ...(sink.progress ? { progress: async (p) => { if (alive) await sink.progress?.(p); } } : {}),
    };
    return {
      lane: make(own, () => alive),
      end() {
        alive = false;
        if (unfinished.size) void sink.retract?.([...unfinished]).catch(onError);
      },
    };
  }

  let current = fresh();
  gate.onRefusal(() => {
    const old = current;
    old.end();                                   // first: whatever stopping it brings out goes nowhere
    current = fresh();
    if (started) void current.lane.start().catch(onError);
    ended.push(old.lane);
    endings.push(old.lane.stop().catch(onError));
  });
  return {
    async start() { started = true; await current.lane.start(); },
    async stop() { await Promise.all([current.lane.stop(), ...endings]); },
    feedAudio: (...frame) => current.lane.feedAudio(...frame),
    feedMixedAudio: (...frame) => current.lane.feedMixedAudio(...frame),
    recordHint: (...hint) => current.lane.recordHint(...hint),
    // Sound from before a refusal that was never transcribed is still reported, but no longer whose it was.
    missingRanges: () => [...ended, current.lane].flatMap((lane) => lane.missingRanges?.() ?? [])
      .map((r) => (r.speakerName && gate.isOut({ name: r.speakerName }) ? { ...r, speakerName: '' } : r)),
    coverageLine: () => current.lane.coverageLine?.() ?? '',
  };
}
