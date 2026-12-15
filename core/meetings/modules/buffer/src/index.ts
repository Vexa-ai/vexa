/**
 * @vexa/transcribe-buffer — the shared confirmation core.
 *
 * The LocalAgreement-N confirm primitive the mixed transcription engine drives: a
 * turn's unconfirmed window is re-submitted to Whisper, and only words stable
 * across N (default 3) consecutive passes confirm. The driver owns the buffer/cut/
 * turn-lifecycle and calls this to decide what may confirm, carrying the returned
 * history; it pairs the threshold with a TTL idle-finalize so stricter agreement
 * never strands pending text.
 *
 * Pure + deterministic; pinned by the confirm-loop golden (src/local-agreement.test.ts).
 */
export { localAgreement, words, longestCommonWordPrefix, commonWordPrefix } from './local-agreement.js';
export type { AgreementSegment, AgreementResult } from './local-agreement.js';
export { LanguagePin } from './language-pin.js';
export type { LanguageAnswer, LanguagePinOptions } from './language-pin.js';
// Faithful shared copy of the Google Meet transcription window. Google Meet keeps its
// pipeline-local implementation in this release; Teams imports this copy only after parity proof.
export { GmeetCompatibleBuffer, rms as gmeetCompatibleRms } from './gmeet-compatible-buffer.js';
export type {
  GmeetCompatibleBufferConfig,
  GmeetCompatibleSubmissionTrigger,
} from './gmeet-compatible-buffer.js';
