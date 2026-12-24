/**
 * What stops besides the frames when nobody may be captured any more: speech still waiting to be transcribed, and the
 * recording, which is a mix the page makes and so does not pass the gate.
 */
import type { BotRecordingSink } from '../recording/chunk-sink.js';
import type { BotPipeline, Transcribe } from '../transcription/index.js';
import type { RefusalGate } from './gate.js';

/** Feeds the lane what the gate passes, and has it forget the channels of a person who is left out. For a source whose
 *  every frame says whose it is. */
export function feedUntilRefused(gate: Pick<RefusalGate, 'onPass' | 'onRefusal' | 'isOut'>, lane: Pick<BotPipeline, 'feedAudio' | 'forget'>): void {
  const owners = new Map<number, string>();
  gate.onPass(({ channel, name, key, pcm, tsMs }) => {
    if (key) owners.set(channel, key);
    lane.feedAudio(channel, name, pcm, tsMs);
  });
  gate.onRefusal(() => { for (const [channel, key] of owners) if (gate.isOut({ key })) lane.forget?.(channel); });
}

/** Once `over` (the gate is closed, unless told otherwise), a call answers at once with no speech. A refusal ends every
 *  call that waits for its turn or for an answer and is over by then, or that its lane no longer wants because one person
 *  was left out (`hint.wanted`). A lane that cannot tell whose words a call holds is replaced at a refusal
 *  (lane-that-forgets.ts), so all its calls are over. The caller sends nothing more either: the speech client asks both
 *  before each request. */
export function transcribeUntilRefused(
  transcribe: Transcribe, gate: Pick<RefusalGate, 'state' | 'onRefusal'>, over: () => boolean = () => gate.state === 'closed',
): Transcribe {
  const nothing: Awaited<ReturnType<Transcribe>> = { text: '', language: '', duration: 0, segments: [] };
  const guarded: Transcribe = (...args) => new Promise((resolve, reject) => {
    if (over()) { resolve(nothing); return; }
    const wanted = args[2]?.wanted;
    const forget = gate.onRefusal(() => { if (over() || wanted?.() === false) resolve(nothing); });
    transcribe(...args).then(resolve, reject).finally(forget);
  });
  return Object.assign(guarded, transcribe);             // the lane reads properties of the function
}

/** Only while the gate is open and nobody is left out is a chunk kept: the recording is a mix of everybody. The chunk then being recorded is lost whole, as part of it may be sound
 *  from after the refusal. `close` still marks the recording as complete. */
export function recordingUntilRefused(recording: BotRecordingSink, gate: Pick<RefusalGate, 'state' | 'isOut'>): BotRecordingSink {
  return {
    chunk: (...args) => { if (gate.state === 'open' && !gate.isOut({})) recording.chunk(...args); },
    startFailed: (error) => recording.startFailed(error),
    close: (key) => recording.close(key),
    // An empty recording is no fault when somebody asked for the end before the first chunk.
    report: () => (gate.state === 'closed' ? undefined : recording.report()),
  };
}
