/**
 * What stops besides the frames when nobody may be captured any more: speech still waiting to be transcribed, and the
 * recording, which is a mix the page makes and so does not pass the gate.
 */
import type { BotRecordingSink } from '../recording/chunk-sink.js';
import type { Transcribe } from '../transcription/index.js';
import type { RefusalGate } from './gate.js';

/** Once the gate is closed, a call answers at once with no speech, also one that waits for its turn or for an answer.
 *  The caller sends nothing more either: the speech client asks the gate before each request (`maySend`). */
export function transcribeUntilRefused(transcribe: Transcribe, gate: Pick<RefusalGate, 'state' | 'onRefusal'>): Transcribe {
  const nothing: Awaited<ReturnType<Transcribe>> = { text: '', language: '', duration: 0, segments: [] };
  const guarded: Transcribe = (...args) => new Promise((resolve, reject) => {
    if (gate.state === 'closed') { resolve(nothing); return; }
    const forget = gate.onRefusal(() => resolve(nothing));
    transcribe(...args).then(resolve, reject).finally(forget);
  });
  return Object.assign(guarded, transcribe);             // the lane reads properties of the function
}

/** Only while the gate is open is a chunk kept. The chunk then being recorded is lost whole, as part of it may be sound
 *  from after the refusal. `close` still marks the recording as complete. */
export function recordingUntilRefused(recording: BotRecordingSink, gate: Pick<RefusalGate, 'state'>): BotRecordingSink {
  return {
    chunk: (...args) => { if (gate.state === 'open') recording.chunk(...args); },
    startFailed: (error) => recording.startFailed(error),
    close: (key) => recording.close(key),
    // An empty recording is no fault when somebody asked for the end before the first chunk.
    report: () => (gate.state === 'closed' ? undefined : recording.report()),
  };
}
