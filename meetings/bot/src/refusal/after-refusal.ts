/**
 * What stops besides the frames when nobody may be captured any more: speech still waiting to be transcribed, and the
 * recording, which is a mix the page makes and so does not pass the gate.
 */
import type { BotRecordingSink } from '../recording/chunk-sink.js';
import type { Transcribe } from '../transcription/index.js';
import type { RefusalGate } from './gate.js';

type Gate = Pick<RefusalGate, 'state'>;

/** Once the gate is closed, no more speech is sent, and an answer still on its way counts as no speech. */
export function transcribeUntilRefused(transcribe: Transcribe, gate: Gate): Transcribe {
  const nothing: Awaited<ReturnType<Transcribe>> = { text: '', language: '', duration: 0, segments: [] };
  const closed = (): boolean => gate.state === 'closed';
  const guarded: Transcribe = async (...args) => {
    if (closed()) return nothing;
    const answer = await transcribe(...args);
    return closed() ? nothing : answer;                  // it may have closed during the call
  };
  return Object.assign(guarded, transcribe);             // the lane reads properties of the function
}

/** Once the gate is closed, no chunk is kept. The chunk then being recorded is lost whole, as part of it may be sound
 *  from after the refusal. `close` still marks the recording as complete. */
export function recordingUntilRefused(recording: BotRecordingSink, gate: Gate): BotRecordingSink {
  return {
    chunk: (...args) => { if (gate.state !== 'closed') recording.chunk(...args); },
    startFailed: (error) => recording.startFailed(error),
    close: (key) => recording.close(key),
    // An empty recording is no fault when somebody asked for the end before the first chunk.
    report: () => (gate.state === 'closed' ? undefined : recording.report()),
  };
}
