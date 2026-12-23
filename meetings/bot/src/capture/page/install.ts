/**
 * What is put into every page of the browser before the meeting loads: the capture script, and the hooks that must
 * be in place before the platform's own scripts run.
 *
 * The capture script defines window.VexaBrowserUtils; the scripts after it call it. No step is fatal to the launch.
 */
import type { BrowserContext, Page } from '@vexa/remote-browser';
import { isMixedLanePlatform, type Invocation } from '../../config/index.js';
import { BROWSER_UTILS_PATH, type CaptureScript } from '../capture-loader.js';

/** Document-start script that installs the Teams codec guard from the bundle (every frame). */
export const TEAMS_CODEC_GUARD_INIT =
  `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installTeamsCodecGuard && window.VexaBrowserUtils.installTeamsCodecGuard({}); } catch (e) {}`;

/** Mirrors each remote WebRTC audio track into the page, for the platforms with no <audio> per participant. */
const REMOTE_AUDIO_HOOK_INIT =
  `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installRemoteAudioHook && window.VexaBrowserUtils.installRemoteAudioHook({}); } catch (e) {}`;

/** Reads who speaks off the Telemost media engine's signalling socket. */
const TELEMOST_SIGNAL_TAP_INIT =
  `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installTelemostSignalTap && window.VexaBrowserUtils.installTelemostSignalTap(); } catch (e) {}`;

/** Logs uncaught page errors and rejections: message and stack, or the type and target of a bare event. */
const PAGE_FAULT_LOGGER_INIT = `(() => {
  var report = function (m) { try { (window.logBot || console.error)('[page-fault] ' + m); } catch (e) {} };
  window.addEventListener('unhandledrejection', function (ev) {
    var r = ev && ev.reason;
    var msg = (r && (r.message || r.name)) ? ((r.name || 'Error') + ': ' + (r.message || '')) : String(r);
    var stack = (r && r.stack) ? r.stack : '(no stack)';
    report('unhandledrejection: ' + msg + ' :: ' + stack);
  });
  window.addEventListener('error', function (ev) {
    var msg;
    if (ev && ev.error && (ev.error.message || ev.error.stack)) {
      msg = (ev.error.name || 'Error') + ': ' + (ev.error.message || '') + ' :: ' + (ev.error.stack || '(no stack)');
    } else {
      var t = ev && ev.target;
      var tag = t && (t.tagName || t.nodeName);
      var src = t && (t.src || t.href || t.currentSrc);
      msg = 'event type=' + (ev && ev.type) + (tag ? ' target=' + tag : '') + (src ? ' src=' + src : '') + ' isTrusted=' + (ev && ev.isTrusted);
    }
    report('error: ' + msg);
  });
})();`;

export async function installPageScripts(
  context: BrowserContext,
  page: Page,
  inv: Invocation,
  captureScript?: Promise<CaptureScript>,
): Promise<void> {
  // Voice-agent gate the page reads to decide whether to keep the mic hot (production parity).
  await context.addInitScript(`window.__vexa_voice_agent_enabled = ${!!inv.voiceAgentEnabled};`);
  // Inject the page-side capture bundle on every navigation (defines window.VexaBrowserUtils).
  await context.addInitScript(await (captureScript ?? { path: BROWSER_UTILS_PATH })).catch(() => {
    // The bundle may be loaded by other means in some images; capture wiring degrades to the
    // inline fallback below. Never fatal at launch.
  });

  // #593 A1: a page-context global fault logger, installed at document-start on EVERY frame/nav so
  // gmeet + teams + zoom all inherit it. Before this, the only error-shaped line on the bot's stdout
  // for a Teams join was the platform's OWN `Unhandled rejection {isTrusted:true}` — a bare DOM Event
  // that misdirected #593 (it's Teams' VQE worklet, unrelated to our Node throw). This handler names
  // the actual reason (message + stack) AND, for a bare Event, its type/target — so the {isTrusted}
  // line is finally identified rather than mistaken for the cause. Non-fatal at launch (like neighbors).
  await context.addInitScript(PAGE_FAULT_LOGGER_INIT).catch(() => { /* never fatal at launch */ });

  // Teams' calling config (`/config/v<N>/`) can switch a call to Microsoft's own audio codecs
  // (`audioWasmCodec`: SATIN/MUCH, SDP `audio/L16`), which Teams decodes itself through insertable
  // streams — the native remote track the hook below mirrors then carries packets and no samples,
  // and the bot records silence. The guard rewrites that config so the call stays on Opus. It wraps
  // fetch, so it MUST be in place before Teams' own scripts run: document start, every frame.
  if (inv.platform === 'teams') {
    await context.addInitScript(TEAMS_CODEC_GUARD_INIT).catch(() => { /* non-fatal */ });
  }

  // Zoom/Teams expose NO per-participant <audio> in the DOM — install the WebRTC hook so each
  // remote audio track is mirrored into a hidden <audio> element (→ __vexaCapturedRemoteAudioStreams)
  // the mixed lane combines. Jitsi rides the same hook: its remote audio also arrives as WebRTC
  // tracks, and hooking RTCPeerConnection is version-proof where its DOM <audio> ids are not.
  // MUST run before the page builds its RTCPeerConnections; addInitScript
  // runs at document-start, after the bundle above has defined window.VexaBrowserUtils. (L4 — Zoom/Teams.)
  if (isMixedLanePlatform(inv.platform)) {
    await context.addInitScript(REMOTE_AUDIO_HOOK_INIT).catch(() => { /* non-fatal */ });
  }
  // Telemost's WHO: the media engine's own slot VAD, read off the call frame's signalling socket —
  // which exists from the first moments of the call, so the tap must be in place at document start,
  // like the audio hook above. Every frame gets it; only the engine socket is read.
  if (inv.platform === 'telemost') {
    await context.addInitScript(TELEMOST_SIGNAL_TAP_INIT).catch(() => { /* non-fatal: the watcher falls back to the tiles */ });
  }

  // Observability (L4): route the page-side capture's log(m) → container stdout. gmeet-capture
  // calls window.logBot?.(...) ("stream N connected", "capture started with N stream(s)", …); without
  // exposing it those vanish and the capture is invisible. context.exposeFunction persists across the
  // navigation to the meeting URL. Also forward page console errors/capture markers so faults surface.
  await context.exposeFunction('logBot', (m: string) => console.log(`[page] ${m}`)).catch(() => { /* already registered */ });
  page.on('console', (msg) => {
    const t = msg.text();
    if (/perspeaker|capture|stream|vexabrowser|audiocontext|error|fail/i.test(t)) console.log(`[page-console:${msg.type()}] ${t}`);
  });
}
