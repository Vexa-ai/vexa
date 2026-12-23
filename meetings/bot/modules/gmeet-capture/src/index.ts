/**
 * @vexa/gmeet-capture — the Google Meet capture layer (browser).
 *
 * Per-channel audio + the glow active-speaker → capture.v1 (the name bound onto each channel at the
 * source), and the in-call chat (reader + sender). Runs INSIDE the meeting page (injected by the bot,
 * or loaded by the extension) — zero node/back imports; the host wires the emitted frames to a
 * capture.v1 sink (bot: in-process; extension: WebSocket via @vexa/capture-codec). The capture.v1
 * model + wire codec is @vexa/capture-codec.
 */
export { createPcmCaptureNode, WORKLET_SRC, PCM_WORKLET_PROCESSOR } from "./pcm-worklet.js";
export { createGmeetCapture } from "./audio.js";
export type { GmeetCapture } from "./audio.js";
export { createGmeetSpeakers } from "./speakers.js";
export type { GmeetSpeakers } from "./speakers.js";
export { createGmeetCaptureV1, pickBoundName } from "./capture.js";
export type { GmeetCaptureV1, GmeetCaptureV1Options } from "./capture.js";
export { GmeetChannelBinder } from "./naming.js";
export type { GmeetChannelBinderOptions } from "./naming.js";
export {
  createGmeetChat, sendGmeetChatMessage, openGmeetChatPanel, prepareGmeetChatSend, rememberGmeetChatSent,
  awaitGmeetChatLanded, countGmeetChatLines, isRecaptcha, isShown, gmeetChatPanelState,
  findGmeetChatContainer, findGmeetChatComposer, findGmeetChatSendButton, findGmeetChatToggle,
  GMEET_CHAT_COMPOSER_MARK, GMEET_CHAT_SEND_MARK,
} from "./chat/reader.js";
export type {
  GmeetChat, GmeetChatHit, GmeetChatMessage, GmeetChatOptions, GmeetChatSendFailure, GmeetChatSendResult,
} from "./chat/reader.js";
