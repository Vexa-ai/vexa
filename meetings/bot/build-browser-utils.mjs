#!/usr/bin/env node
/**
 * Build the page-side capture bundle → dist/browser-utils.global.js.
 *
 * This is the v0.12 equivalent of production's
 *   services/vexa-bot/core/build-browser-utils.js
 * but driven by esbuild instead of a hand-rolled CommonJS-wrapper, because the
 * v0.12 capture bricks are ESM (NodeNext) and import each other by relative path.
 *
 * WHY a bundle (not a bot dependency): the page-side capture module
 * (@vexa/gmeet-capture / @vexa/mixed-capture-core / @vexa/capture-codec) is NOT a
 * bot import (gate:isolation) — it is a BROWSER bundle loaded into the meeting page
 * at runtime. capture/bridge.ts injects this file via addInitScript so that
 * `window.VexaBrowserUtils.*` is present on every navigation; the Node side imports
 * nothing from those packages (PCM crosses the Playwright boundary as plain
 * `(speakerIndex, number[])` over page.exposeFunction).
 *
 * THE CONTRACT (what capture/bridge.ts calls on window.VexaBrowserUtils):
 *   • createGmeetCapture({ log, onAudio })        — gmeet lane per-channel PCM
 *   • createGmeetSpeakers({ log })                — gmeet lane glow → litNames()
 *   • createGmeetPeople({ log, onChange })        — whether somebody joined → __vexaPeople
 *   • createMixedAudioCapture(stream, onPcm)      — mixed lane (zoom/teams)
 *   • createCsrcPoll({ onTransition, … })         — mixed lane transport sensor (CSRC transitions)
 *   • createGmeetChat({ log, onMessage, selfName }) — gmeet chat reader → __vexaChatMessage
 *   • sendGmeetChatMessage(text) / postJitsiChatMessage(text) — the acts.v1 chat_send senders
 *   • createTeamsChat({ admittedAt, … })         — Teams chat reader → __vexaChatMessage
 *   • prepareTeamsChatSend / awaitTeamsChatLanded — the same two steps on Teams
 *   • prepareGmeetChatSend(text)                  — marks the Meet composer + send for trusted input
 *   • awaitGmeetChatLanded(text, before, ms)      — a Meet send counts once its line is in the list
 * We additionally expose the rest of the gmeet capture surface
 * (GmeetChannelBinder, createPcmCaptureNode, createGmeetCaptureV1, pickBoundName,
 * installRemoteAudioHook) so the global mirrors production's shape and the same
 * module the extension runs.
 *
 * esbuild resolves the @vexa/* entries by absolute path (computed below from the
 * workspace layout), so this build does NOT depend on the capture packages being
 * linked into the bot's node_modules (they are not — see gate:isolation).
 */
import { build } from 'esbuild';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// bot dir = meetings/bot ; modules live at meetings/bot/modules/*
const MODULES = path.resolve(__dirname, 'modules');

/** Resolve a workspace capture brick's built ESM entry (dist/index.js). */
function moduleEntry(pkgDir) {
  const entry = path.join(MODULES, pkgDir, 'dist', 'index.js');
  if (!fs.existsSync(entry)) {
    throw new Error(
      `[build-browser-utils] missing built entry: ${entry}\n` +
      `  Build the capture bricks first (pnpm --filter @vexa/${pkgDir} build).`,
    );
  }
  return entry;
}

const GMEET = moduleEntry('gmeet-capture');       // @vexa/gmeet-capture
const MIXED = moduleEntry('mixed-capture-core');  // @vexa/mixed-capture-core
const RECORD = moduleEntry('record-chunker');     // @vexa/record-chunker (MediaRecorder → recording.v1)
const JITSI = moduleEntry('jitsi-capture');       // @vexa/jitsi-capture (dominant-speaker hints + chat)
const TEAMS = moduleEntry('teams-capture');       // @vexa/teams-capture (voice-level-outline speaker hints)
const ZOOM = moduleEntry('zoom-capture');         // @vexa/zoom-capture (active-speaker DOM watcher → 'dom-active' hints)

// In-memory entry: import the bricks and hang them on window.VexaBrowserUtils with
// the EXACT names capture/bridge.ts reaches for. esbuild bundles the relative
// imports each brick makes (pcm-capture, gmeet-speakers, …) into one IIFE.
const entryContents = `
import {
  createGmeetCapture,
  createGmeetSpeakers,
  createGmeetPeople,
  createGmeetCaptureV1,
  pickBoundName,
  GmeetChannelBinder,
  createPcmCaptureNode,
  createGmeetChat,
  sendGmeetChatMessage,
  openGmeetChatPanel,
  prepareGmeetChatSend,
  awaitGmeetChatLanded,
} from ${JSON.stringify(GMEET)};
import {
  createMixedAudioCapture,
  createMixWatch,
  newCaptureContext,
  installRemoteAudioHook,
  selectTeamsMixStreams,
  mainAudioProvedSilent,
  createCsrcPoll,
  installTeamsCodecGuard,
  startInboundCodecWatch,
  createTileTrackNamer,
} from ${JSON.stringify(MIXED)};
import {
  createRecordingTap,
  playbackFailed,
  revivePlayback,
} from ${JSON.stringify(RECORD)};
import {
  createJitsiSpeakers,
  createJitsiChat,
  postJitsiChatMessage,
} from ${JSON.stringify(JITSI)};
import {
  createTeamsSpeakers,
  createTeamsCaptions,
  createTeamsChat,
  prepareTeamsChatSend,
  awaitTeamsChatLanded,
} from ${JSON.stringify(TEAMS)};
import {
  createZoomSpeakers,
  createZoomChat,
  prepareZoomChatSend,
  confirmZoomChatSend,
  awaitZoomChatLanded,
  sendZoomChatMessage,
  createTrackNameResolver,
} from ${JSON.stringify(ZOOM)};

const VexaBrowserUtils = {
  // ── gmeet lane (per-participant capture + glow attribution) ──
  createGmeetCapture,        // capture/bridge.ts: w.VexaBrowserUtils.createGmeetCapture
  createGmeetSpeakers,       // capture/bridge.ts: w.VexaBrowserUtils.createGmeetSpeakers (litNames())
  createGmeetPeople,         // capture/page/per-channel.ts: whether somebody joined (participant-audio)
  createGmeetCaptureV1,      // the v1 producer (source-bound glow name)
  pickBoundName,
  GmeetChannelBinder,
  createPcmCaptureNode,
  createGmeetChat,           // capture/bridge.ts: w.VexaBrowserUtils.createGmeetChat (chat reader)
  sendGmeetChatMessage,      // capture/bridge.ts createChatSender: acts.v1 chat_send on google_meet
  openGmeetChatPanel,
  prepareGmeetChatSend,      // capture/bridge.ts createChatSender: marks composer + send for trusted input
  awaitGmeetChatLanded,      // capture/bridge.ts createChatSender: the trusted send's landing check
  // ── mixed lane (zoom/teams single combined stream) ──
  createMixedAudioCapture,   // capture/bridge.ts: w.VexaBrowserUtils.createMixedAudioCapture
  installRemoteAudioHook,
  createMixWatch,            // capture/bridge.ts superviseMix: is the mixed chain running at all
  newCaptureContext,         // capture/bridge.ts setupMix: 16 kHz context, with or without an output device
  selectTeamsMixStreams,     // capture/bridge.ts setupMix: Teams mix vs fail-open (one impl, unit-tested)
  mainAudioProvedSilent,     // capture/bridge.ts setupMix: presence is not liveness — abandon a silent mix
  createCsrcPoll,            // capture/bridge.ts: the transport sensor (RTP contributing sources → transitions)
  installTeamsCodecGuard,    // capture/bridge.ts launchBrowser: Teams calling config never enables a proprietary audio codec
  startInboundCodecWatch,    // capture/bridge.ts Teams lane: logs the negotiated inbound audio codec
  createTileTrackNamer,      // capture/bridge.ts setupPerTrack: Nextcloud Talk channel ↔ tile name
  // ── recording (all platforms): MediaRecorder → recording.v1 chunks ──
  createRecordingTap,        // capture/bridge.ts: w.VexaBrowserUtils.createRecordingTap
  playbackFailed,            // capture/bridge.ts superviseMix: did the page stop playing remote audio
  revivePlayback,            // capture/bridge.ts superviseMix: start it again
  // ── jitsi lane (dominant-speaker naming hints + chat over the app's own state) ──
  createJitsiSpeakers,       // capture/bridge.ts: w.VexaBrowserUtils.createJitsiSpeakers
  createJitsiChat,           // capture/bridge.ts: w.VexaBrowserUtils.createJitsiChat
  postJitsiChatMessage,       // capture/chat-send.ts createChatSender: acts.v1 chat_send on jitsi
  // ── teams lane (voice-level "blue-square" outline → speaker hints) ──
  createTeamsChat,           // capture/page/teams-chat.ts: opens and reads the chat
  prepareTeamsChatSend,      // capture/chat-send.ts: marks composer + send for trusted input
  awaitTeamsChatLanded,      // capture/chat-send.ts: the landing check
  createTeamsSpeakers,       // capture/bridge.ts: w.VexaBrowserUtils.createTeamsSpeakers
  createTeamsCaptions,       // capture/bridge.ts: w.VexaBrowserUtils.createTeamsCaptions (live CC → diagnostics)
  // ── zoom lane (active-speaker DOM watcher → 'dom-active' naming hints) ──
  createZoomSpeakers,        // capture/bridge.ts: w.VexaBrowserUtils.createZoomSpeakers
  createZoomChat,            // capture/page/zoom-chat.ts: opens the chat panel and reads it, for stop words
  prepareZoomChatSend,       // capture/chat-send.ts: chooses everyone, marks field + send button for trusted input
  confirmZoomChatSend,       // capture/chat-send.ts: the last look before the line goes
  awaitZoomChatLanded,       // capture/chat-send.ts: whether the line shows
  sendZoomChatMessage,       // capture/chat-send.ts: the whole send from inside the page
  createTrackNameResolver,   // capture/bridge.ts setupPerTrack: the pure channel↔name correlator
};

(globalThis).VexaBrowserUtils = VexaBrowserUtils;
if (typeof window !== 'undefined') window.VexaBrowserUtils = VexaBrowserUtils;

// Parity with production's bundle: a no-op leave hook the page may call.
const performLeaveAction = function (reason) {
  if (typeof window !== 'undefined' && window.logBot) {
    window.logBot('Platform-specific leave action triggered: ' + String(reason));
  }
};
(globalThis).performLeaveAction = performLeaveAction;
if (typeof window !== 'undefined') window.performLeaveAction = performLeaveAction;

try {
  console.log('Vexa Browser Utils loaded successfully:', Object.keys(VexaBrowserUtils));
} catch (e) { /* console may be absent in some realms */ }
`;

const OUT = path.join(__dirname, 'dist', 'browser-utils.global.js');
fs.mkdirSync(path.dirname(OUT), { recursive: true });

await build({
  stdin: {
    contents: entryContents,
    resolveDir: __dirname,
    loader: 'js',
    sourcefile: 'browser-utils-entry.js',
  },
  bundle: true,
  format: 'iife',
  platform: 'browser',
  target: ['chrome120'],
  outfile: OUT,
  legalComments: 'none',
  logLevel: 'info',
});

const bytes = fs.statSync(OUT).size;
console.log(`✅ Browser utilities bundle created: ${OUT} (${bytes} bytes)`);
console.log('📦 window.VexaBrowserUtils exposes:');
console.log('  - createGmeetCapture / createGmeetSpeakers / createGmeetPeople / createGmeetCaptureV1 / pickBoundName');
console.log('  - GmeetChannelBinder / createPcmCaptureNode');
console.log('  - createGmeetChat / sendGmeetChatMessage / openGmeetChatPanel / prepareGmeetChatSend / awaitGmeetChatLanded');
console.log('  - createMixedAudioCapture / installRemoteAudioHook / selectTeamsMixStreams / createCsrcPoll');
console.log('  - installTeamsCodecGuard / startInboundCodecWatch');
console.log('  - createJitsiSpeakers / createJitsiChat / postJitsiChatMessage');
console.log('  - createTeamsSpeakers / createTeamsCaptions / createZoomSpeakers / createZoomChat / createTrackNameResolver');
console.log('  - prepareZoomChatSend / confirmZoomChatSend / awaitZoomChatLanded / sendZoomChatMessage');
console.log('  - window.performLeaveAction');
