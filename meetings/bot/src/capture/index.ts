/** The capture folder's one door: what crosses between the meeting page and the bot after it is in the meeting. */
export { startCaptureBridge, restartMixedCapture } from './bridge.js';
export type { ChatSink } from './bridge.js';
export { loadCaptureScript, type CaptureScript } from './capture-loader.js';
export { launchBrowser, type BrowserSession, type LaunchBrowserOptions } from './browser-launch.js';
export { rmsOf } from './frame-taps.js';
export { startRecording } from './recording-tap.js';
export { createSpeakController, type SpeakController } from './speak.js';
export { createChatSender, type ChatSender } from './chat-send.js';
export { isChatRead } from './chat-reading.js';
export type { CsrcRecord, CsrcCapableSink } from './transport-edges.js';
export type { ObservationRecord, ObservationCapableSink } from './observations.js';
export type { TeamsCaptionRecord, CaptionCapableSink } from './teams-captions.js';
