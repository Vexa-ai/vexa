/**
 * Content script (isolated world) — GOOGLE MEET ONLY.
 *
 * Bridges the MAIN-world capture (inpage.ts) and the background service worker:
 *   - relays captured audio / control messages from inpage → background
 *   - forwards START/STOP commands from background → inpage
 *
 * No networking happens here; the background worker owns the WebSocket so it is
 * governed by the extension's host permissions, not Google Meet's page CSP.
 */

import { detectMeeting, onHost } from './meeting';

const VEXA = '[vexa-content]';

// The capture loop (inpage.ts) is registered as a MAIN-world content script in
// the manifest, so Chrome injects it directly (bypassing Google Meet's page CSP
// that would block a <script src> injection). No manual injection needed here.

function sendToInpage(command: string): void {
  window.postMessage({ __vexaControl: true, command }, '*');
}

// The page keeps running its scripts, and an open microphone, after the extension is switched off,
// removed or updated. This script then has no extension to relay to: it stops the page's capture,
// unless a newer copy of it has been injected and the capture is that copy's.
const root = document.documentElement;
const relayId = `${Date.now()}-${Math.random()}`;
root.dataset.vexaRelay = relayId;
let retired = false;
function isRetired(): boolean {
  if (retired) return true;
  const replaced = !!root.dataset.vexaRelay && root.dataset.vexaRelay !== relayId;
  if (!replaced && chrome.runtime?.id) return false;
  retired = true;
  clearInterval(retireTimer);
  if (!replaced) sendToInpage('vexa-stop');
  return true;
}
const retireTimer = setInterval(isRetired, 2000);

// Relay messages coming up from the MAIN-world capture loop.
window.addEventListener('message', (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || data.__vexa !== true || isRetired()) return;

  switch (data.type) {
    case 'audio':
      // Forward one per-speaker PCM chunk to the background WebSocket.
      // speakerName = the glow name bound at the source (gmeet); undefined otherwise.
      chrome.runtime.sendMessage({ type: 'audio', index: data.index, pcm: data.pcm, speakerName: data.speakerName });
      break;
    case 'speakers':
      chrome.runtime.sendMessage({ type: 'speakers', speakers: data.speakers });
      break;
    case 'capture-started':
    case 'capture-stopped':
    case 'inpage-ready':
      chrome.runtime.sendMessage({ type: data.type, streams: data.streams });
      break;
    case 'diag':
      chrome.runtime.sendMessage({ type: 'diag', diag: data.diag });
      break;
    case 'dom_probe':
      chrome.runtime.sendMessage({ type: 'dom_probe', probe: data.probe });
      break;
    case 'speaker_activity':
      chrome.runtime.sendMessage({ type: 'speaker_activity', name: data.name, kind: data.kind, isEnd: data.isEnd });
      break;
    case 'chat-message':
      // Zoom/Teams chat panel message → capture.v1 `chat` event (background encodes it).
      chrome.runtime.sendMessage({ type: 'chat-message', sender: data.sender, text: data.text });
      break;
    case 'recording-chunk':
      // gmeet recording (combined Meet mix → MediaRecorder, @vexa/record-chunker) →
      // background → ingest WS (recording.v1). The MIXED lane records via the offscreen
      // tee instead (RECORDING_CHUNK, pre-encoded), so the two never collide.
      chrome.runtime.sendMessage({ type: 'recording-chunk', seq: data.seq, isFinal: data.isFinal, mimeType: data.mimeType, base64: data.base64 });
      break;
  }
});

// Commands from the panel → background → content → inpage.
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === 'BEGIN_CAPTURE') {
    sendToInpage('vexa-start');
    sendResponse({ ok: true });
  } else if (msg.type === 'END_CAPTURE') {
    sendToInpage('vexa-stop');
    sendResponse({ ok: true });
  }
  return true;
});

// --- Auto-start: when this tab is in an actual Google Meet, ask the background
// to start capturing. Meet is an SPA, so the URL can change from a landing page
// to a meeting without a reload — poll for that.
let lastSeenUrl = '';
function checkAutoStart(): void {
  if (isRetired()) return;
  if (location.href === lastSeenUrl) return;
  lastSeenUrl = location.href;
  if (detectMeeting(location.href)) {
    const detectedUrl = location.href;
    // Give the meeting UI / media a moment to come up before requesting auto-start.
    setTimeout(() => chrome.runtime.sendMessage({ type: 'AUTO_START', url: detectedUrl }).catch(() => { /* sw asleep */ }), 1500);
  }
}
checkAutoStart();
setInterval(checkAutoStart, 2000);

// Teams' new web app (teams.cloud.microsoft) + meetings created in-tab NEVER expose
// the meeting id in the URL. Read the canonical thread id (19:meeting_…@thread.v2)
// from the page (DOM + same-origin storage) and report it so the background can key
// the session. Scan until found (stable per meeting), then stop.
function isTeamsHost(): boolean {
  return onHost(location.hostname, 'teams.microsoft.com')
    || onHost(location.hostname, 'teams.live.com')
    || location.hostname === 'teams.cloud.microsoft';
}
let teamsReported = false;
function checkTeamsMeeting(): void {
  if (teamsReported || !isTeamsHost() || isRetired()) return;
  let blob = '';
  try { blob = document.documentElement.outerHTML; } catch { /* */ }
  try { blob += ' ' + JSON.stringify({ ...sessionStorage, ...localStorage }); } catch { /* */ }
  const m = blob.match(/19:meeting_[A-Za-z0-9_\-]+@thread\.v2/);
  if (m) {
    teamsReported = true;
    chrome.runtime.sendMessage({ type: 'MEETING_HINT', meeting: { platform: 'teams', nativeMeetingId: m[0] } }).catch(() => { /* sw asleep */ });
    console.log(`${VEXA} teams meeting id (from DOM): ${m[0]}`);
  }
}
checkTeamsMeeting();
setInterval(checkTeamsMeeting, 2000);

console.log(`${VEXA} ready on ${location.href}`);
