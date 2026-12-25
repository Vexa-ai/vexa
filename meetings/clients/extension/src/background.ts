/**
 * Background service worker — every supported platform.
 *
 * Owns the single WebSocket to the desktop ingest (ws://localhost:9099/ingest).
 * Because it runs in the extension's own context with host permissions, its
 * WebSocket is NOT subject to Google Meet's page CSP. It receives per-speaker
 * PCM chunks from the content script, encodes each into a capture.v1 binary
 * frame (@vexa/capture-codec encodeAudioFrame) and streams it to the desktop.
 *
 * Control flow: panel → START/STOP here → open/close WS and tell the meeting
 * tab's content script to begin/end capture.
 */

import { detectMeeting, hasLeftMeeting, isMixedHost, MeetingRef } from './meeting';
import { resolveEndpoints } from './endpoints';
import { ingestSocket } from './ingest-socket';
import { encodeAudioFrame, encodeEvent, encodeRecordingChunk, decodeRecordingChunk } from '@vexa/capture-codec';
import { type CaptureStatus, isActive, onFrameObserved, noSignalCheck } from './capture-liveness';
import { MIC_INDEX, MIC_SETTING, hasOptInMic, micAllowed } from './local-mic';

interface SessionState {
  status: CaptureStatus;
  /** Capture suspended (audio/hints dropped) but the session stays alive —
   *  resume continues the SAME meeting. Stop ends it. */
  paused: boolean;
  tabId: number | null;
  meetingId: number | null;
  platform: string | null;
  nativeMeetingId: string | null;
  streams: number;
  error: string | null;
  /** build-stamp.txt as read when THIS service worker loaded. The panel compares
   *  it to the on-disk stamp to detect a stale SW (reload deferred during capture). */
  swBuild: string;
  /** Newer build sitting on disk while reload is deferred (set by the stamp
   *  watcher). Lets the panel show "Reload now" even when the panel itself is
   *  equally stale (panelBuild == swBuild blind spot). */
  diskBuild: string;
}

const state: SessionState = {
  status: 'idle',
  paused: false,
  tabId: null,
  meetingId: null,
  platform: null,
  nativeMeetingId: null,
  streams: 0,
  error: null,
  swBuild: '',
  diskBuild: '',
};

// Endpoint resolution is deployment-aware (src/endpoints.ts): the chosen
// `deployment` preset (default 'desktop' → ws://localhost:9099/ingest +
// http://localhost:8056) unless explicit ingestUrl/gatewayUrl override it. ONE
// build thus serves desktop + lite + compose + helm. Every endpoint read below
// goes through resolveEndpoints(cfg) — there is no separate default constant.

let ws: WebSocket | null = null;

/** Changes whenever a session starts or ends. Work that waited (a storage read, the offscreen
 *  document, a timer) compares it before it opens anything, so nothing opens for a session that
 *  ended meanwhile. */
let session = 0;

/** tabCapture stream id, minted on the toolbar-click gesture (that click is the
 *  only event that grants activeTab, which getMediaStreamId requires). Used for
 *  MIXED-lane tabs (YouTube + Zoom + Teams) where the offscreen mixed captor is
 *  the audio source. */
let tabStreamId: string | null = null;

/** MIXED-lane platforms: the whole tab's audio is one mixed stream the desktop
 *  diarizes (channel 999, via the offscreen tabCapture), as opposed to Google
 *  Meet's per-participant in-page <audio> capture. Zoom and Teams additionally
 *  feed speaker-name hints from their inpage zoom-/msteams-speakers DOM. */
const MIXED = new Set(['youtube', 'zoom', 'teams']);
const isMixed = (p: string | null | undefined): boolean => !!p && MIXED.has(p);
/** Mixed-lane MEETINGS have a local participant: their tab audio carries only the remote
 *  side. The local mic ("You", channel 1000) is captured in-page alongside it only when the
 *  person has switched it on in the panel (local-mic.ts), however the session was started. */
async function openMicIfAllowed(tabId: number): Promise<void> {
  const current = session, revision = micRevision;
  const cfg = await chrome.storage.local.get([MIC_SETTING]);
  if (revision === micRevision) micOn = cfg[MIC_SETTING] === true;   // else the switch moved meanwhile and is newer
  if (session !== current || state.tabId !== tabId || !isActive(state.status)) return;   // the session ended meanwhile
  if (!micAllowed(state.platform, micOn)) return;
  chrome.tabs.sendMessage(tabId, { type: 'BEGIN_CAPTURE' }).catch(() => { /* content not ready */ });
}
/** The switch as last seen. Read again before the microphone opens; until then it counts as off. */
let micOn = false;
let micRevision = 0;
// The switch takes effect at once: on opens the microphone of a running session, off releases it.
// Off reaches the tab whatever the session's status is: a microphone may be open without a session.
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !(MIC_SETTING in changes)) return;
  micRevision++;
  micOn = changes[MIC_SETTING].newValue === true;
  if (!hasOptInMic(state.platform) || state.tabId === null) return;
  if (!micOn) endPageCapture();
  else if (isActive(state.status)) openMicIfAllowed(state.tabId);
});

// ── P21 capture liveness: state is EARNED by observed frames, not the Start command.
const NO_SIGNAL_MS = 6000;
let startedAt = 0;     // when the WS went 'ready' (warm-up grace baseline)
let lastFrameAt = 0;   // last audio frame actually observed (0 = none yet this session)
let framesSeen = 0;    // audio frames observed this session

/** Per-tab meeting ref captured from a JOIN URL the tab navigated through. Teams'
 *  new web app (teams.cloud.microsoft) and Zoom's web client STRIP the meeting id
 *  from the URL once you're in — only the join link (/meet/<id>, /j/<id>) carries
 *  it. We remember it per tab and reuse it when the in-meeting URL no longer has it. */
const tabMeeting = new Map<number, MeetingRef>();
const rememberMeeting = (tabId: number, url?: string): void => {
  const m = url ? detectMeeting(url) : null;
  if (m && tabId != null) tabMeeting.set(tabId, m);
};
const meetingForTab = (tabId: number | null | undefined, url?: string): MeetingRef | null =>
  (url ? detectMeeting(url) : null) || (tabId != null ? tabMeeting.get(tabId) ?? null : null);

function broadcastStatus(): void {
  chrome.runtime.sendMessage({ type: 'STATUS', state }).catch(() => { /* panel may be closed */ });
}

/** Ensure the offscreen document exists. USER_MEDIA covers the voice-notepad mic
 *  AND the tabCapture getUserMedia; AUDIO_PLAYBACK covers re-playing the captured
 *  tab audio to the speakers (tab capture otherwise mutes the tab). */
async function ensureOffscreen(): Promise<void> {
  await staleOffscreenClosed;
  const has = await (chrome.offscreen as any).hasDocument?.().catch(() => false);
  if (has) return;
  await chrome.offscreen.createDocument({
    url: 'offscreen.html',
    reasons: [chrome.offscreen.Reason.USER_MEDIA, chrome.offscreen.Reason.AUDIO_PLAYBACK],
    justification: 'Microphone and meeting/media audio capture and re-play',
  }).catch((e) => { if (!String(e).includes('single offscreen')) throw e; });
}

/** The offscreen document outlives the service worker, and so do the microphone and tab audio open
 *  in it. A worker that just started has no session, so whatever is still open there is closed. */
const staleOffscreenClosed: Promise<void> = (async () => {
  try {
    if (await (chrome.offscreen as any).hasDocument?.()) await chrome.offscreen.closeDocument();
  } catch { /* none open */ }
})();

/** Start the mixed tab-audio capture (offscreen) for the current media session. */
function startTabAudio(): void {
  const current = session;
  if (!tabStreamId) {
    // The access granted by the toolbar click lasts while the tab stays on the site, so a session
    // started again after a stop or a lost connection gets a new stream without another click.
    if (state.tabId === null) return;
    chrome.tabCapture.getMediaStreamId({ targetTabId: state.tabId }, (id) => {
      const refused = !!chrome.runtime.lastError || !id;
      if (session !== current) return;
      if (refused) {
        state.error = 'tab audio needs a click — open the panel from the toolbar icon on this tab';
        broadcastStatus();
        return;
      }
      tabStreamId = id;
      startTabAudio();
    });
    return;
  }
  ensureOffscreen()
    .then(() => (session === current ? chrome.runtime.sendMessage({ type: 'TAB_CAPTURE_START', streamId: tabStreamId }) : null))
    .then((res: any) => {
      if (session === current && res && res.ok === false) { state.error = `tab capture: ${res.error}`; broadcastStatus(); }
    })
    .catch((e) => { state.error = `tab capture: ${e.message}`; broadcastStatus(); });
}

async function startCaptureForTab(tabId: number, url: string, meetingRef?: MeetingRef): Promise<void> {
  if (isActive(state.status)) return;

  // An explicit ref wins. No meeting anywhere → voice-notepad mode: capture the
  // mic via the offscreen document under the synthetic 'note' platform.
  const meeting = meetingRef || meetingForTab(tabId, url)
    || { platform: 'note' as any, nativeMeetingId: `note-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}` };

  const current = ++session;
  state.status = 'connecting';
  state.paused = false;
  state.tabId = tabId;
  state.platform = meeting.platform;
  state.nativeMeetingId = meeting.nativeMeetingId;
  state.error = null;
  broadcastStatus();

  const cfg = await chrome.storage.local.get(['apiKey', 'deployment', 'ingestUrl', 'language']);
  if (session !== current) return;   // stopped before the connection was opened
  const apiKey: string = cfg.apiKey || '';
  // Deployment-aware: the preset's ingest unless an explicit ingestUrl overrides it.
  const ingestUrl: string = resolveEndpoints(cfg).ingestUrl;
  const language: string = cfg.language || 'auto';

  // The key rides the subprotocol list (ws.v1 § Connect), never the URL: see ingest-socket.ts.
  const sock = ingestSocket(ingestUrl, meeting, language, apiKey);

  let socket: WebSocket;
  try {
    ws = socket = sock.protocols.length ? new WebSocket(sock.url, sock.protocols) : new WebSocket(sock.url);
  } catch (err: any) {
    state.status = 'error'; state.error = `WS open failed: ${err.message}`; broadcastStatus(); return;
  }
  socket.binaryType = 'arraybuffer';

  socket.onmessage = (ev) => {
    if (ws !== socket) return;   // a session that already ended
    try {
      const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : '');
      if (msg.type === 'ready') {
        state.meetingId = msg.meeting_id;
        // P21: connected + capture begun, but NO frame yet → 'starting', not 'capturing'.
        // The first observed audio frame (sendAudio) earns 'capturing'; the watchdog flips
        // to 'no-signal' if none arrives — so the panel can't show "Listening" over silence.
        state.status = 'starting';
        startedAt = Date.now(); lastFrameAt = 0; framesSeen = 0;
        broadcastStatus();
        shipTelemetry('session-ready');
        if (state.platform === 'note') {
          ensureOffscreen()
            .then(() => (session === current ? chrome.runtime.sendMessage({ type: 'NOTE_CAPTURE_START' }) : null))
            .then((res: any) => {
              if (session === current && res && res.ok === false) {
                endSession('error', res.error === 'NotAllowedError' ? 'mic-permission' : `Mic capture failed: ${res.error}`);
              }
            })
            .catch((e) => { if (session === current) endSession('error', `Offscreen failed: ${e.message}`); });
        } else if (isMixed(state.platform)) {
          // MIXED-lane tab (YouTube, Zoom): no per-participant <audio> we capture
          // in-page. Capture the whole tab's audio in the OFFSCREEN document
          // instead (a dedicated low-load page where the ScriptProcessor runs
          // smoothly) → channel 999, diarized by the desktop's mixed pipeline.
          // Zoom additionally feeds speaker-name hints from its inpage DOM. The
          // toolbar click that opened this session already minted the stream id;
          // use it now.
          startTabAudio();
          if (state.tabId !== null) openMicIfAllowed(state.tabId);
        } else {
          // Page-side capture (Google Meet): local mic ("You") + per-participant
          // <audio> elements, captured in-page by inpage.ts.
          if (state.tabId !== null) {
            chrome.tabs.sendMessage(state.tabId, { type: 'BEGIN_CAPTURE' }).catch(() => { /* content not ready */ });
          }
        }
      } else if (msg.type === 'superseded') {
        // A newer session took over this meeting (SW reload / reconnect race).
        // Stop quietly — the successor is already capturing.
        stopCapture();
      } else if (msg.type === 'ended') {
        // Meeting was stopped server-side (dashboard Stop / API delete) — end
        // capture so the panel and the dashboard agree.
        rememberStopped();
        stopCapture();
      } else if (msg.type === 'error') {
        endSession('error', msg.message);
      }
    } catch { /* non-JSON frame; ignore */ }
  };

  // A lost connection ends the session and releases everything it opened.
  socket.onerror = () => { if (ws === socket) endSession('error', 'WebSocket error'); };
  socket.onclose = () => { if (ws === socket) endSession('idle'); };
}

/** Release the page's capture: the microphone on Zoom and Teams, everything on Google Meet. */
function endPageCapture(): void {
  if (state.tabId === null) return;
  chrome.tabs.sendMessage(state.tabId, { type: 'END_CAPTURE' }).catch(() => { /* tab gone */ });
}

/** Release every microphone and stream the session opened and close its connection. The tab and
 *  platform stay known, so a later switch-off still reaches the page. */
function endSession(status: 'idle' | 'error', error: string | null = null): void {
  session++;
  if (state.platform === 'note') {
    chrome.runtime.sendMessage({ type: 'NOTE_CAPTURE_STOP' }).catch(() => { /* offscreen gone */ });
  } else if (isMixed(state.platform)) {
    // MIXED-lane tab: the tab audio is captured in the offscreen document, the microphone in-page.
    chrome.runtime.sendMessage({ type: 'TAB_CAPTURE_STOP' }).catch(() => { /* offscreen gone */ });
    if (hasOptInMic(state.platform)) endPageCapture();
  } else {
    endPageCapture();
  }
  tabStreamId = null;
  const socket = ws;
  ws = null;   // before close(): its close event belongs to a session that already ended
  if (socket) { try { socket.close(); } catch { /* ignore */ } }
  state.status = status;
  state.error = error;
  state.paused = false;
  state.meetingId = null;
  state.streams = 0;
  startedAt = 0; lastFrameAt = 0; framesSeen = 0;   // P21 liveness counters
  broadcastStatus();
}

// A meeting the person stopped does not start again by itself in the same tab: the page asks for an
// automatic start each time its address changes or its scripts are injected again. Kept in session
// storage because the worker may restart in between.
const stoppedKey = (tabId: number): string => `stopped:${tabId}`;
function rememberStopped(): void {
  if (state.tabId === null || !state.nativeMeetingId) return;
  chrome.storage.session.set({ [stoppedKey(state.tabId)]: state.nativeMeetingId }).catch(() => { /* not kept */ });
}

/** Manual start from the panel — targets the active tab. */
async function startCaptureActiveTab(): Promise<void> {
  const current = session;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (session !== current) return;   // stopped before it began
  if (!tab || !tab.id || !tab.url) {
    state.status = 'error'; state.error = 'No active tab'; broadcastStatus(); return;
  }
  chrome.storage.session.remove(stoppedKey(tab.id)).catch(() => { /* nothing stored */ });
  return startCaptureForTab(tab.id, tab.url);
}

/** Auto-start when a meeting tab reports it's in a meeting (if enabled + configured). */
async function maybeAutoStart(tabId?: number, url?: string, meetingRef?: MeetingRef): Promise<void> {
  if (!tabId || !url) return;
  if (isActive(state.status)) return;
  const current = session;
  const cfg = await chrome.storage.local.get(['autoStart', 'apiKey']);
  if (cfg.autoStart === false) return;          // default ON
  if (!cfg.apiKey) return;                       // need an API key configured first
  const meeting = meetingRef || meetingForTab(tabId, url);
  if (!meeting) return;
  const stopped = await chrome.storage.session.get([stoppedKey(tabId)]);
  if (stopped[stoppedKey(tabId)] === meeting.nativeMeetingId) return;
  if (session !== current) return;   // something started or stopped meanwhile
  startCaptureForTab(tabId, url, meetingRef);
}

async function stopCapture(): Promise<void> {
  // Stop is a CONTRACT: finalize the meeting NOW (active → completed) via the
  // gateway REST call. The WS close alone leaves the meeting 'active' for the
  // ingest server's reconnect grace (~60s) — "stop" must mean stopped.
  const ended = { platform: state.platform, nativeMeetingId: state.nativeMeetingId };
  if (ended.platform && ended.nativeMeetingId && ended.platform !== 'note') {
    chrome.storage.local.get(['apiKey', 'deployment', 'gatewayUrl']).then((cfg) => {
      // Deployment-aware: the preset's gateway unless an explicit gatewayUrl overrides it.
      const gw = resolveEndpoints(cfg).gatewayUrl.replace(/\/+$/, '');
      return fetch(`${gw}/extension/sessions/end`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-API-Key': cfg.apiKey || '' },
        body: JSON.stringify({ platform: ended.platform, native_meeting_id: ended.nativeMeetingId }),
      });
    }).catch(() => { /* non-fatal: the ingest grace-period finalize covers it */ });
  }
  endSession('idle');
  shipTelemetry('session-stop');
  trackFrames.clear();
  lastSpeakerMap = {};
  for (const k of Object.keys(pageDiags)) delete pageDiags[k];
}

// Pack and forward one per-speaker PCM chunk.
const trackFrames = new Map<number, { frames: number; lastAt: number }>();
function sendAudio(index: number, pcm: number[], speakerName?: string): void {
  if (state.paused) return; // paused: capture runs, nothing ships
  // The switch governs what is sent as well as what is opened.
  if (index === MIC_INDEX && hasOptInMic(state.platform) && !micOn) return;
  // P21 EVIDENCE: a real frame is what earns 'capturing' (promotes starting/no-signal → capturing).
  lastFrameAt = Date.now(); framesSeen++;
  const promoted = onFrameObserved(state.status);
  if (promoted !== state.status) { state.status = promoted; state.error = null; broadcastStatus(); }
  const t = trackFrames.get(index) || { frames: 0, lastAt: 0 };
  t.frames++; t.lastAt = Date.now();
  trackFrames.set(index, t);
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  // capture.v1 wire codec — capture-time stamped HERE (pre-network), never at receipt.
  // speakerName (gmeet glow, bound at the source) rides on the frame when present.
  ws.send(encodeAudioFrame(index, Date.now(), Float32Array.from(pcm), speakerName));
}

/** What of a WebM recording's first chunk holds no sound: everything before its first Cluster
 *  (EBML header, Segment, Info, Tracks). Every later chunk needs it to play. */
function webmHeaderOnly(bytes: Uint8Array): Uint8Array {
  for (let i = 0; i + 4 <= bytes.length; i++) {
    if (bytes[i] === 0x1f && bytes[i + 1] === 0x43 && bytes[i + 2] === 0xb6 && bytes[i + 3] === 0x75) return bytes.subarray(0, i);
  }
  return bytes;
}
/** A WebM recording's first chunk taken while paused, cut to its header: held, and sent before the first
 *  chunk after Resume. A recording paused until it ends sends nothing. */
let heldHeader: { session: number; frame: ArrayBuffer } | null = null;
function sendHeldHeader(socket: WebSocket): void {
  if (heldHeader && heldHeader.session === session) socket.send(heldHeader.frame);
  heldHeader = null;
}

// Relay one recording.v1 chunk (offscreen tee) over the ingest WS. The frame is
// ALREADY a capture-codec REC1 frame (encoded offscreen) — relay it as bytes; the
// desktop's decodeRecordingChunk discriminates it from an audio frame. Same WS,
// same paused/open guards as audio, but for a WebM recording's first chunk, whose
// header is kept without its sound while paused.
function sendRecordingFrame(frame: number[]): void {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const buf = Uint8Array.from(frame).buffer;
  if (state.paused) {
    const r = decodeRecordingChunk(buf);
    if (r && r.seq === 0 && r.format === 'webm') heldHeader = { session, frame: encodeRecordingChunk(r.seq, r.isFinal, r.format, webmHeaderOnly(r.bytes)) };
    return;
  }
  sendHeldHeader(ws);
  ws.send(buf);
}

// Forward one RECORDING chunk (recording.v1) from the GMEET inpage tee over the
// same WS. The inpage's @vexa/record-chunker emits base64 WebM/WAV (raw, NOT yet
// a REC1 frame — unlike the offscreen tee, which pre-encodes); we decode + frame
// it for the desktop's recording.v1 consumer (master.<fmt> on the final chunk).
// Gated by `paused` like audio, but for a WebM recording's first chunk, whose header is kept
// without its sound. (The mixed-lane offscreen tee uses RECORDING_CHUNK → sendRecordingFrame
// above, which relays an already-encoded frame verbatim.)
function sendRecordingChunk(seq: number, isFinal: boolean, mimeType: string, base64: string): void {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const fmt = (mimeType || '').toLowerCase().includes('wav') ? 'wav' : 'webm';
  if (state.paused && (seq !== 0 || fmt !== 'webm')) return;
  const bin = atob(base64 || '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  if (state.paused) { heldHeader = { session, frame: encodeRecordingChunk(seq, isFinal, fmt, webmHeaderOnly(bytes)) }; return; }
  sendHeldHeader(ws);
  ws.send(encodeRecordingChunk(seq, isFinal, fmt, bytes));
}

// ── Telemetry: merged extension state → ingest server /telemetry ──────────
// Page diag (attribution/captured-element state) + session state + per-track
// frame counters, POSTed every 10s while a session is live (plus on status
// changes). Server keeps a ring buffer readable via GET /telemetry — debugging
// needs no client-side copy-paste. Transcript text never enters telemetry (page
// diag scrubs DOM free-text to random words on exit).
const pageDiags: Record<string, any> = {};
let lastSpeakerMap: Record<string, string> = {};
async function shipTelemetry(reason: string): Promise<void> {
  try {
    const cfg = await chrome.storage.local.get(['deployment', 'ingestUrl']);
    const ingest: string = resolveEndpoints(cfg).ingestUrl;
    const url = ingest.replace(/^ws/, 'http').replace(/\/ingest.*$/, '/telemetry');
    const frames: Record<string, any> = {};
    for (const [idx, t] of trackFrames) frames[idx] = { frames: t.frames, msSinceAudio: Date.now() - t.lastAt };
    await fetch(url, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        reason,
        state: { ...state },
        speakerMap: lastSpeakerMap,
        trackFrames: frames,
        wsOpen: !!ws && ws.readyState === WebSocket.OPEN,
        page: Object.values(pageDiags).find((d: any) => d?.top) || null,
        frames: pageDiags,
      }),
    });
  } catch { /* telemetry must never break capture */ }
}
setInterval(() => {
  if (isActive(state.status) || state.status === 'error') shipTelemetry('interval');
}, 10000);

// P21 no-frames watchdog: a started/active capture with no observed frame for
// NO_SIGNAL_MS flips to 'no-signal' with an actionable cause (P18 liveness, client-side) —
// the "Listening — capturing 0 stream(s)" case becomes a visible, self-diagnosing state.
setInterval(() => {
  const r = noSignalCheck({
    status: state.status, paused: state.paused, frames: framesSeen,
    lastFrameAt, startedAt, now: Date.now(), noSignalMs: NO_SIGNAL_MS, mixed: isMixed(state.platform),
  });
  if (r && r.status !== state.status) { state.status = r.status; state.error = r.error; broadcastStatus(); shipTelemetry('no-signal'); }
}, 2000);

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  switch (msg.type) {
    case 'START':
      startCaptureActiveTab(); sendResponse({ ok: true }); break;
    case 'AUTO_START':
      // Prefer the URL the content script saw at detection time.
      maybeAutoStart(sender.tab?.id, msg.url || sender.tab?.url, msg.meeting); sendResponse({ ok: true }); break;
    case 'MEETING_HINT':
      // Content script read a meeting id from the page DOM (Teams web app — the id is
      // never in the URL). Remember it for this tab so the mint + session can use it.
      if (sender.tab?.id != null && msg.meeting?.platform && msg.meeting?.nativeMeetingId) tabMeeting.set(sender.tab.id, msg.meeting);
      sendResponse({ ok: true }); break;
    case 'STOP':
      rememberStopped(); stopCapture(); sendResponse({ ok: true }); break;
    case 'PAUSE':
      state.paused = true; broadcastStatus(); shipTelemetry('pause');
      sendResponse({ ok: true }); break;
    case 'RESUME':
      // The pause was silent on purpose: the no-signal grace runs again from now.
      state.paused = false; lastFrameAt = Date.now(); broadcastStatus(); shipTelemetry('resume');
      sendResponse({ ok: true }); break;
    case 'RELOAD_NOW':
      // Dev escape hatch: force the deferred reload even mid-capture so a stale
      // background can be replaced on demand.
      stopCapture().finally(() => chrome.runtime.reload());
      sendResponse({ ok: true }); break;
    case 'STATUS':
      sendResponse({ state }); break;
    case 'PREFLIGHT':
      // Tell the panel what Start would do, so it can pre-grant mic permission
      // for note mode (offscreen documents can't show permission prompts).
      chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
        sendResponse({ mode: meetingForTab(tab?.id, tab?.url) ? 'meeting' : 'note' });
      }).catch(() => sendResponse({ mode: 'note' }));
      return true;
    case 'audio':
      // Audio captured in a page belongs to the session of that tab only.
      if (sender.tab && sender.tab.id !== state.tabId) break;
      sendAudio(msg.index, msg.pcm, msg.speakerName); break;
    case 'RECORDING_CHUNK':
      // recording.v1 chunk from the offscreen tee — already a fully-encoded
      // capture-codec frame (REC1 magic), relayed VERBATIM as binary over the
      // SAME ingest WS as audio. The desktop's decodeRecordingChunk tells it
      // apart from an audio frame. Dropped while paused, like audio.
      sendRecordingFrame(msg.frame); break;
    case 'recording-chunk':
      // recording.v1 chunk from the GMEET inpage tee — raw base64 WebM/WAV, encoded
      // into a REC1 frame HERE (the offscreen tee pre-encodes; this lane doesn't).
      if (sender.tab && sender.tab.id !== state.tabId) break;
      sendRecordingChunk(msg.seq, msg.isFinal, msg.mimeType, msg.base64); break;
    // Names, hints, chat and page diagnostics belong to the session of the captured tab only, as its
    // audio does; a message with no tab comes from the extension's own pages.
    case 'speakers':
      if (sender.tab && sender.tab.id !== state.tabId) break;
      Object.assign(lastSpeakerMap, msg.speakers || {});
      if (ws && ws.readyState === WebSocket.OPEN) {
        const ts = Date.now(); // capture.v1: index→name map → speaker-joined events
        for (const [idx, name] of Object.entries(msg.speakers || {}))
          if (name) ws.send(encodeEvent({ kind: 'speaker-joined', ts, speaker: String(name), detail: { index: Number(idx) } }));
      }
      break;
    case 'diag':
      if (sender.tab && sender.tab.id !== state.tabId) break;
      if (msg.diag) pageDiags[`${msg.diag.top ? 'top' : 'sub'}:${msg.diag.frame || '?'}`] = msg.diag;
      break;
    case 'dom_probe':
      // RESEARCH: route the audio↔tile co-location probe to the desktop for logging.
      if (sender.tab && sender.tab.id !== state.tabId) break;
      if (msg.probe && ws && ws.readyState === WebSocket.OPEN) ws.send(encodeEvent({ kind: 'dom-probe', ts: Date.now(), speaker: '', detail: { probe: msg.probe } } as any));
      break;
    case 'speaker_activity':
      // Timestamped DOM hint for the server-side cluster↔name binder.
      // Dropped while paused — hints must not describe un-shipped audio.
      if (state.paused) break;
      if (sender.tab && sender.tab.id !== state.tabId) break;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(encodeEvent({ kind: 'active-speaker', ts: Date.now(), speaker: msg.name || '', detail: { hint: msg.kind || 'dom-active', isEnd: !!msg.isEnd } }));
      }
      break;
    case 'chat-message':
      // capture.v1 `chat` event — sender + text from the Zoom/Teams chat panel.
      // Dropped while paused: nothing said or typed during a pause is kept.
      if (state.paused) break;
      if (sender.tab && sender.tab.id !== state.tabId) break;
      if (ws && ws.readyState === WebSocket.OPEN && (msg.text || msg.sender)) {
        ws.send(encodeEvent({ kind: 'chat', ts: Date.now(), speaker: String(msg.sender || ''), text: String(msg.text || ''), detail: { source: 'meeting-chat' } }));
      }
      break;
    case 'capture-started':
      if (sender.tab && sender.tab.id !== state.tabId) break;
      state.streams = msg.streams || 0; broadcastStatus(); break;
    case 'capture-stopped':
      break;
  }
  return true;
});

// If the captured tab closes, tear down + forget its remembered meeting id.
chrome.tabs.onRemoved.addListener((tabId) => {
  tabMeeting.delete(tabId);
  chrome.storage.session.remove(stoppedKey(tabId)).catch(() => { /* nothing stored */ });
  if (tabId === state.tabId) stopCapture();
});

// Remember the meeting id from any JOIN URL a tab passes through (teams.microsoft.com
// /meet/<id>, zoom /j/<id>, …) BEFORE the SPA strips it: teams.cloud.microsoft and
// Zoom's web client only expose the id in the join link, not the in-meeting URL.
// Keyed by tab; reused by the toolbar mint + session bootstrap via meetingForTab.
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  rememberMeeting(tabId, changeInfo.url || tab?.url || undefined);
});

// The captured tab went to a page that is not the meeting: stop, or whatever is opened there would
// go on being captured.
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (tabId !== state.tabId || !changeInfo.url || !isActive(state.status)) return;
  if (hasLeftMeeting(state.platform, changeInfo.url)) stopCapture();
});

// If the captured tab RELOADS mid-session (user refresh, SPA hard nav), the
// fresh page never saw BEGIN_CAPTURE — rewire it automatically so capture and
// attribution resume without manual Stop/Start.
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tabId !== state.tabId || changeInfo.status !== 'complete') return;
  if (!isActive(state.status)) return;
  if (state.platform === 'note') return;
  // Same tab, DIFFERENT meeting (user joined a new call) → the session must
  // restart bound to the new native id, not keep writing into the old meeting.
  const detected = tab?.url ? detectMeeting(tab.url) : null;
  if (detected && state.nativeMeetingId && detected.nativeMeetingId !== state.nativeMeetingId) {
    shipTelemetry('meeting-changed-restart');
    stopCapture().then(() => maybeAutoStart(tabId, tab!.url!));
    return;
  }
  const current = session;
  setTimeout(() => {
    if (session !== current) return;   // stopped meanwhile
    // The mixed lane has nothing else to restart in-page: its hints run from page load.
    if (isMixed(state.platform)) openMicIfAllowed(tabId);
    else chrome.tabs.sendMessage(tabId, { type: 'BEGIN_CAPTURE' }).catch(() => { /* content not ready yet */ });
    shipTelemetry('tab-reloaded-rewire');
  }, 1500);
  // A reload INVALIDATES the tab-capture stream id — the offscreen captor keeps a
  // DEAD stream, so remote audio (ch999) silently stops while DOM hints keep
  // working (the "flaky / hints but no transcript" symptom). Re-mint and re-attach.
  // activeTab persists across a SAME-ORIGIN reload, so getMediaStreamId succeeds
  // without a new click; if the tab crossed origin (activeTab dropped) we can't
  // mint headlessly — surface a clear ask instead of dying silently.
  if (isMixed(state.platform)) {
    chrome.tabCapture.getMediaStreamId({ targetTabId: tabId }, (id) => {
      const refused = !!chrome.runtime.lastError || !id;
      if (session !== current) return;   // stopped meanwhile
      if (refused) {
        state.error = 'remote audio lost on reload — click the Vexa toolbar icon on this tab to resume';
        broadcastStatus(); shipTelemetry('tab-reloaded-remint-failed'); return;
      }
      tabStreamId = id;
      startTabAudio();                       // re-attach the offscreen captor to the fresh stream
      shipTelemetry('tab-reloaded-remint');
    });
  }
});

// On service-worker startup (extension load OR reload), re-inject the capture
// scripts into Meet AND Zoom tabs that are ALREADY open: an extension reload
// orphans every existing tab's content scripts (they can't reach the new SW),
// which repeatedly cost us live sessions silently running stale code. inpage.ts
// does a graceful takeover of any orphaned instance.
async function reinjectIntoOpenMeetingTabs(): Promise<void> {
  let tabs: chrome.tabs.Tab[] = [];
  try {
    tabs = await chrome.tabs.query({
      url: [
        'https://meet.google.com/*',
        'https://*.zoom.us/*',
        'https://teams.microsoft.com/*',
        'https://teams.live.com/*',
        'https://teams.cloud.microsoft/*',
      ],
    });
  } catch { return; }
  for (const t of tabs) {
    if (t.id == null) continue;
    try {
      await chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ['content.js'] });
      await chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ['inpage.js'], world: 'MAIN' });
    } catch { /* chrome:// or unloadable frame — skip */ }
  }
}
reinjectIntoOpenMeetingTabs();

// Toolbar click handling. We do NOT use openPanelOnActionClick, because the click
// on the toolbar icon is the ONLY event that grants activeTab on the current tab
// — and chrome.tabCapture.getMediaStreamId needs that activeTab. So on a MIXED-
// lane tab (YouTube, Zoom) we also mint the tab-capture stream id under this
// invocation and stash it for the next Start.
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch(() => { /* older Chrome */ });
// NOTE: listener is intentionally NOT async, and sidePanel.open() is the FIRST
// statement — it must run synchronously within the click gesture or Chrome
// rejects it ("must be called in response to a user gesture"). Minting the
// tab-capture stream id can happen after: it needs the activeTab grant (which the
// invocation gives and which persists), not the live gesture.
chrome.action.onClicked.addListener((tab) => {
  if (tab?.id == null) return;
  chrome.sidePanel.open({ tabId: tab.id }).catch(() => { /* older Chrome / already open */ });

  // MIXED-lane tabs (YouTube, Zoom) capture the whole tab's audio via the
  // offscreen mixed captor — mint the stream id now while activeTab is granted.
  const needsTab = !!isMixed(meetingForTab(tab.id, tab.url)?.platform) || (!!tab.url && isMixedHost(tab.url));
  if (needsTab) {
    chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id }, (id) => {
      if (chrome.runtime.lastError || !id) {
        state.error = `tab audio: ${chrome.runtime.lastError?.message || 'no stream id'}`; broadcastStatus(); return;
      }
      tabStreamId = id;
      // A session auto-started on this tab before the click has no tab audio yet; the stream
      // id expires within seconds, so attach the captor now instead of waiting for a Start.
      if (isActive(state.status) && state.tabId === tab.id && isMixed(state.platform)) startTabAudio();
    });
  }
});

// Dev auto-reload: build.mjs rewrites build-stamp.txt on every build; when the
// on-disk stamp changes (e.g. dist/ is an SSHFS/rsync mirror of a remote build),
// reload the extension from disk. Cheap local-resource fetch; inert for any
// packaged build where the stamp never changes.
const stampUrl = chrome.runtime.getURL('build-stamp.txt');
let knownStamp: string | null = null;
fetch(stampUrl).then(r => r.text()).then(s => { knownStamp = s; state.swBuild = s; }).catch(() => { /* no stamp */ });
setInterval(async () => {
  try {
    const cur = await fetch(stampUrl, { cache: 'no-store' }).then(r => r.text());
    if (knownStamp && cur && cur !== knownStamp) {
      // Never hot-reload mid-capture — reload() restarts capture, churns the
      // ingest session, and resets the transcription buffer. Defer until idle.
      // The panel surfaces a "background stale → Reload now" banner so the dev
      // isn't stuck on old code (esp. with auto-start keeping capture on).
      if (isActive(state.status)) {
        state.diskBuild = cur; broadcastStatus(); return;
      }
      chrome.runtime.reload();
    }
  } catch { /* stamp unreadable; skip */ }
}, 2000);
