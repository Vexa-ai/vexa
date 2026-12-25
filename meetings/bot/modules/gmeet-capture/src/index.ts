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
export { createGmeetPeople } from "./people.js";
export type { GmeetPeopleState } from "./people.js";
export { createGmeetCaptureV1, pickBoundName } from "./capture.js";
export type { GmeetCaptureV1, GmeetCaptureV1Options } from "./capture.js";
export { GmeetChannelBinder } from "./naming.js";
export type { GmeetChannelBinderOptions } from "./naming.js";
export {
  createGmeetChat,
  sendGmeetChatMessage,
  prepareGmeetChatSend,
  awaitGmeetChatLanded,
  countGmeetChatLines,
  GMEET_CHAT_COMPOSER_MARK,
  GMEET_CHAT_SEND_MARK,
  openGmeetChatPanel,
  gmeetChatPanelState,
  findGmeetChatContainer,
  findGmeetChatComposer,
  findGmeetChatSendButton,
  findGmeetChatToggle,
  rememberGmeetChatSent,
  isRecaptcha,
  isShown,
} from "./chat/index.js";
export type {
  GmeetChat,
  GmeetChatMessage,
  GmeetChatOptions,
  GmeetChatHit,
  GmeetChatSendFailure,
  GmeetChatSendResult,
} from "./chat/index.js";
