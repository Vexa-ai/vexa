/**
 * The front door: everything a caller may import from this module.
 */
export { GmeetCompatibleBuffer } from './gmeet-compatible-buffer.js';
export { rms as gmeetCompatibleRms } from './submit.js';
export type { GmeetCompatibleSubmissionTrigger } from './submit.js';
export type { GmeetCompatibleBufferConfig } from './config.js';

export { speakerInLog } from './speaker-in-log.js';
export { localAgreement, longestCommonWordPrefix } from './local-agreement.js';
