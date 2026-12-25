/**
 * One log line when a call ends and not a single word was published. It says how far the call's audio got, in counts
 * only: never text, names or audio.
 */
import type { TranscriptSink } from '../orchestrator/ports.js';
import type { BotPipeline, Transcribe } from './lane.js';

const SAMPLE_RATE = 16_000;

/** The first step that brought nothing. */
export type EmptyTranscriptReason =
  | 'no-audio'            // capture delivered no frame
  | 'nothing-sent'        // audio came, and none of it was sent to speech-to-text
  | 'no-answer'           // every request failed
  | 'nothing-recognised'  // speech-to-text answered without words
  | 'nothing-published';  // words were recognised, and no row was completed

interface CallCounts { audioSamples: number; requests: number; answers: number; answersWithWords: number }

export function emptyTranscriptReason(counts: CallCounts): EmptyTranscriptReason {
  if (counts.audioSamples === 0) return 'no-audio';
  if (counts.requests === 0) return 'nothing-sent';
  if (counts.answers === 0) return 'no-answer';
  if (counts.answersWithWords === 0) return 'nothing-recognised';
  return 'nothing-published';
}

/** Counts one call on its way through a lane. Wrap the three seams, then watch the lane's end. */
export class EmptyTranscriptWatch {
  private readonly counts: CallCounts = { audioSamples: 0, requests: 0, answers: 0, answersWithWords: 0 };
  /** Completed rows with text that still stand. */
  private readonly published = new Set<string>();
  private reported = false;

  constructor(private readonly platform: string, private readonly log: (line: string) => void = console.warn) {}

  transcribe(call: Transcribe): Transcribe {
    return async (pcm, prompt, hint) => {
      this.counts.requests++;
      const result = await call(pcm, prompt, hint);
      this.counts.answers++;
      if (result.text?.trim()) this.counts.answersWithWords++;
      return result;
    };
  }

  sink(sink: TranscriptSink): TranscriptSink {
    return {
      publish: (segment) => {
        if (segment.completed !== false && segment.text.trim()) this.published.add(segment.segment_id);
        return sink.publish(segment);
      },
      ...(sink.retract ? { retract: (ids: string[]) => {
        for (const id of ids) this.published.delete(id);
        return sink.retract!(ids);
      } } : {}),
      ...(sink.progress ? { progress: (report) => sink.progress!(report) } : {}),
      ...(sink.settle ? { settle: (budgetMs: number) => sink.settle!(budgetMs) } : {}),
    };
  }

  lane(lane: BotPipeline): BotPipeline {
    const { feedAudio, feedMixedAudio, stop } = lane;
    return Object.assign(lane, {
      feedAudio: (...frame: Parameters<BotPipeline['feedAudio']>) => {
        this.counts.audioSamples += frame[2].length;
        feedAudio.apply(lane, frame);
      },
      feedMixedAudio: (...frame: Parameters<BotPipeline['feedMixedAudio']>) => {
        this.counts.audioSamples += frame[0].length;
        feedMixedAudio.apply(lane, frame);
      },
      stop: async (budgetMs?: number) => {
        await stop.call(lane, budgetMs);
        this.report();
      },
    });
  }

  private report(): void {
    if (this.reported || this.published.size > 0) return;
    this.reported = true;
    const { audioSamples, requests, answers, answersWithWords } = this.counts;
    this.log(`[bot] call ended with no words: platform=${this.platform} reason=${emptyTranscriptReason(this.counts)}`
      + ` audio_s=${Math.round(audioSamples / SAMPLE_RATE)} requests=${requests} answers=${answers}`
      + ` answers_with_words=${answersWithWords}`);
  }
}
