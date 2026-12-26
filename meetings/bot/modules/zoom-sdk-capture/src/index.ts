/**
 * The door of zoom-sdk-capture: everything another package may import.
 */
export { createSdkCapture } from './capture.js';
export type { SdkCapture, SdkCaptureOptions } from './capture.js';
export type { CaptureMode, SdkAudioFrame, SdkCaptureEvent, SdkCapturePort } from './port.js';
export { PcmDecimator } from './audio.js';
export type { SdkCaptureFault } from './faults.js';
