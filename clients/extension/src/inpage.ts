/**
 * In-page capture (MAIN world) — Google Meet (per-participant) + Zoom/Teams (mixed).
 *
 * GOOGLE MEET: the bot's browser-side per-speaker capture loop — each
 * participant's <audio>/<video> MediaStream is wired into an AudioWorklet that
 * emits resampled 16 kHz PCM. Where the bot called
 * window.__vexaPerSpeakerAudioData(index, data) across the Playwright bridge, we
 * postMessage the chunk to the content script, which relays it to the background
 * service worker's WebSocket (capture.v1 → the desktop ingest).
 *
 * ZOOM / MS TEAMS (MIXED lane): the remote side is captured by the offscreen
 * document (the whole tab's mixed audio, chrome.tabCapture → channel 999, diarized
 * by the desktop's mixed pipeline). In the page, two things happen: from page load
 * it emits speaker-name HINTS from the zoom-speakers / msteams-speakers DOM
 * (post('speaker_activity', …); Zoom 'dom-active', Teams blue-square 'dom-outline'),
 * which the background relays as capture.v1 active-speaker events to name the
 * mixed clusters server-side; and it captures the local microphone ("You",
 * channel 1000) while the person has it switched on (local-mic.ts), between the
 * background's BEGIN_CAPTURE and END_CAPTURE.
 *
 * It must run in the MAIN world (not the isolated content-script world) so it
 * can read the page-assigned el.srcObject MediaStream objects directly.
 *
 * Speaker attribution is the SHARED bricks @vexa/gmeet-capture (gmeet-speakers),
 * @vexa/zoom-capture (zoom-speakers), and @vexa/teams-capture (msteams-speakers)
 * — one algorithm for bot and extension.
 */

import {
  createGmeetSpeakers, GmeetSpeakers,
  createGmeetCapture, GmeetCapture, GmeetChannelBinder,
  createPcmCaptureNode,
} from '@vexa/gmeet-capture';
import { onHost } from './meeting';
import { MIC_INDEX } from './local-mic';
import { createZoomSpeakers, ZoomSpeakers, createZoomChat, ZoomChat } from '@vexa/zoom-capture';
import { createTeamsSpeakers, TeamsSpeakers, createTeamsChat, TeamsChat } from '@vexa/teams-capture';
import { createRecordingTap, type RecordingTap } from '@vexa/record-chunker';

(() => {
  const TAG = '[vexa-inpage]';

  // Takeover: if an older inpage instance is alive in this page (extension was
  // reloaded and re-injected), stop it completely before installing this one —
  // otherwise both capture and post duplicate audio/diag messages.
  try { (window as any).__vexaInpageTeardown?.(); } catch { /* old instance gone */ }

  // Capture epoch — the SINGLE source of truth for "who owns capture in this
  // page". Teardown-pointer chaining alone is racy (the pointer is overwritten by
  // each new instance and START can reach several instances), which let multiple
  // instances capture the same <audio> elements → 2-3× duplicated PCM (the
  // captured-audio stutter). Each instance claims a higher epoch on load; any
  // instance that is no longer the newest refuses to post audio and self-stops.
  const myEpoch = (((window as any).__vexaCaptureEpoch as number) || 0) + 1;
  (window as any).__vexaCaptureEpoch = myEpoch;
  const isCurrent = () => (window as any).__vexaCaptureEpoch === myEpoch;

  const TARGET_SAMPLE_RATE = 16000;

  let running = false;
  // Counts starts. A start waits several times (the permission prompt, the audio worklet, the
  // participants' media); after each wait it goes on only if it was not stopped meanwhile.
  let startCount = 0;
  let countTimer: number | null = null;
  const contexts: AudioContext[] = [];

  // Per-participant Meet capture — SHARED gmeet brick (one codebase, bot + ext).
  let gmeetCapture: GmeetCapture | null = null;
  // Meeting RECORDING (separate concern from transcription): the combined Meet mix
  // (all participant <audio> elements) → recording.v1 chunks. The desktop stores them
  // and builds master.webm on stop. Meet-only here (per-participant lane); the MIXED
  // lane (YouTube/Zoom/Teams) records the tab stream in the OFFSCREEN document instead.
  let recordingTap: RecordingTap | null = null;
  // Per-channel glow correlation — names each channel from the tile whose glow ONSET
  // aligns with that channel's audio onset (NOT the global glow, which leaks across
  // channels). Fed glow edges from gmeet-speakers; queried per audio frame below.
  const channelBinder = new GmeetChannelBinder();

  let micStream: MediaStream | null = null;

  function post(type: string, payload: any) {
    window.postMessage({ __vexa: true, type, ...payload }, '*');
  }

  // Speaker attribution — shared bricks (one codebase for bot + extension).
  //   Meet: gmeet-speakers (per-track vote/lock)  → window.__vexaGmeetSpeakers
  //   Zoom: zoom-speakers (active-speaker DOM)     → window.__vexaZoomSpeakers
  // Meet capture emits only "who's lit when" HINTS; the per-participant
  // channel→name BINDING happens via the per-channel glow correlator below.
  // Zoom audio is the mixed offscreen tabCapture track (999); we emit the DOM
  // active-speaker timeline as hints that name those clusters server-side.
  let speakers: GmeetSpeakers | null = null;
  let zoomSpeakers: ZoomSpeakers | null = null;
  let zoomChat: ZoomChat | null = null;
  let teamsSpeakers: TeamsSpeakers | null = null;
  let teamsChat: TeamsChat | null = null;

  // Teams hosts (mirrors 0.11 isTeamsHost): teams.live.com, teams.microsoft.com
  // (+ subdomains), teams.cloud.microsoft.
  function isTeamsHost(): boolean {
    return onHost(location.hostname, 'teams.live.com')
      || onHost(location.hostname, 'teams.microsoft.com')
      || location.hostname === 'teams.cloud.microsoft';
  }

  function startSpeakerAttribution(): void {
    if (onHost(location.hostname, 'meet.google.com')) {
      if (speakers) return;
      const selfName = (document.querySelector('[data-self-name]') as HTMLElement | null)
        ?.getAttribute('data-self-name')?.trim() || undefined;
      // Pin the self/host name as never-bindable on a remote channel (the leak-proof
      // backstop — the host's own audio is the mic, never a remote <audio>). Set now if
      // known, and again via onSelf if the data-self-name marker only renders later.
      if (selfName) channelBinder.setSelfName(selfName);
      speakers = createGmeetSpeakers({
        selfName,
        log: (m) => console.log(`${TAG} ${m}`),
        onSelf: (name) => channelBinder.setSelfName(name),
        onSpeaking: (name, isEnd) => {
          channelBinder.recordGlow(name, isEnd, Date.now());   // feed the per-channel correlator
          post('speaker_activity', { name, isEnd, kind: 'dom-active' });
        },
      });
      (window as any).__vexaGmeetSpeakers = speakers;
      console.log(`${TAG} shared gmeet-speakers HINT emitter started (self="${selfName || 'unknown'}")`);
    } else if (onHost(location.hostname, 'zoom.us')) {
      if (zoomSpeakers) return;
      const selfName = (document.querySelector('[data-self-name]') as HTMLElement | null)
        ?.getAttribute('data-self-name')?.trim() || undefined;
      // Zoom audio is the mixed tabCapture track (999) captured by the offscreen
      // document — the inpage does NOT capture audio here. The server diarizes
      // that track into per-speaker clusters; the DOM active-speaker timeline is
      // sent as timestamped HINTS that name those clusters (never track relabels).
      zoomSpeakers = createZoomSpeakers({
        selfName,
        log: (m) => console.log(`${TAG} [zoom] ${m}`),
        onSpeakerChange: (name) => post('speaker_activity', { name: name || '', isEnd: !name, kind: 'dom-active' }),
      });
      (window as any).__vexaZoomSpeakers = zoomSpeakers;
      console.log(`${TAG} shared zoom-speakers HINT emitter started (self="${selfName || 'unknown'}")`);
      // Chat capture — each message becomes a capture.v1 `chat` event. The chat
      // panel must be open for messages to exist in the DOM.
      if (!zoomChat) {
        zoomChat = createZoomChat({
          log: (m) => console.log(`${TAG} [zoom-chat] ${m}`),
          onMessage: ({ sender, text }) => post('chat-message', { sender, text }),
        });
        (window as any).__vexaZoomChat = zoomChat;
      }
    } else if (isTeamsHost()) {
      if (teamsSpeakers) return;
      const selfName = (document.querySelector('[data-self-name]') as HTMLElement | null)
        ?.getAttribute('data-self-name')?.trim() || undefined;
      // Teams audio is the mixed tabCapture track (999) captured by the offscreen
      // document — the inpage does NOT capture audio here. The server diarizes
      // that track into per-speaker clusters; the blue-square (voice-level-stream-
      // outline) timeline is sent as timestamped 'dom-outline' HINTS that name
      // those clusters. msteams-speakers already debounces brief outline flickers
      // (debounceMs default 300 + a 200ms hysteresis state machine).
      teamsSpeakers = createTeamsSpeakers({
        selfName,
        log: (m) => console.log(`${TAG} [teams] ${m}`),
        onSpeaking: (name, _id, isEnd) => post('speaker_activity', { name, isEnd, kind: 'dom-outline' }),
      });
      (window as any).__vexaTeamsSpeakers = teamsSpeakers;
      console.log(`${TAG} shared msteams-speakers HINT emitter started (blue squares, self="${selfName || 'unknown'}")`);
      // Chat capture — each message becomes a capture.v1 `chat` event. The chat
      // panel must be open for messages to exist in the DOM.
      if (!teamsChat) {
        teamsChat = createTeamsChat({
          log: (m) => console.log(`${TAG} [teams-chat] ${m}`),
          onMessage: ({ sender, text }) => post('chat-message', { sender, text }),
        });
        (window as any).__vexaTeamsChat = teamsChat;
      }
    }
  }

  function streamCount(): number {
    return (gmeetCapture ? gmeetCapture.streamCount() : 0) + (micStream ? 1 : 0);
  }

  /**
   * Capture the LOCAL microphone (your own voice). Remote participants live in
   * page media elements; your own voice does not, so we grab it directly. The
   * Meet origin already holds mic permission, so this won't re-prompt.
   */
  async function startMic(live: () => boolean): Promise<void> {
    if (window !== window.top) return; // mic belongs to the top frame only
    let stream: MediaStream | null = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!live()) { release(stream); return; }   // stopped while the permission prompt was open
      micStream = stream;
      const ctx = new AudioContext({ sampleRate: TARGET_SAMPLE_RATE });
      contexts.push(ctx);
      const source = ctx.createMediaStreamSource(stream);
      // AudioWorklet (audio-thread) — the deprecated ScriptProcessor duplicated
      // mic buffers under main-thread load (the captured-audio stutter).
      const node = await createPcmCaptureNode(ctx, (data) => {
        if (!live()) return;
        let maxVal = 0;
        for (let i = 0; i < data.length; i++) { const a = Math.abs(data[i]); if (a > maxVal) maxVal = a; }
        if (maxVal > 0.005 && isCurrent()) post('audio', { index: MIC_INDEX, pcm: Array.from(data) });
      });
      if (!live()) return;   // stop() released the stream and closed the context
      source.connect(node);
      node.connect(ctx.destination);
      post('speakers', { speakers: { [MIC_INDEX]: 'You' } });
      console.log(`${TAG} microphone capture started ("You")`);
    } catch (err: any) {
      console.log(`${TAG} mic capture unavailable: ${err.message}`);
      if (stream) release(stream);
      if (micStream === stream) micStream = null;
    }
  }

  function release(stream: MediaStream): void {
    for (const t of stream.getTracks()) { try { t.stop(); } catch { /* ignore */ } }
  }

  async function start() {
    if (running || !isCurrent()) return;   // a superseded instance never captures
    running = true;
    const mine = ++startCount;
    const live = () => running && startCount === mine && isCurrent();
    console.log(`${TAG} starting capture`);

    startSpeakerAttribution();

    // Your own voice first.
    await startMic(live);
    if (!live()) return;
    post('capture-started', { streams: streamCount() });

    // Per-participant in-page capture is GOOGLE MEET ONLY — Meet exposes native
    // per-participant <audio> elements; wire each into the shared gmeet captor.
    // Zoom AND Teams use the MIXED path instead: one diarized tab-audio channel
    // (999) captured by the OFFSCREEN document, so the inpage captures no audio
    // for them. (Teams Web does expose per-participant WebRTC tracks, but we
    // deliberately do NOT use them — Teams follows Zoom's mixed path exactly.)
    if (onHost(location.hostname, 'meet.google.com')) {
      const capture = createGmeetCapture({
        log: (m) => console.log(`${TAG} ${m}`),
        // Name this channel by PER-CHANNEL correlation: the tile whose glow ONSET
        // aligned with this channel's audio onset (capture.v1 speakerName). NOT the
        // global glow — that leaks one speaker's name onto every channel. undefined
        // until correlated (UNKNOWN), never a guess.
        onAudio: (index, pcm) => {
          if (!isCurrent()) return;
          // Per-channel ENERGY↔GLOW correlation: this channel's name = the tile whose
          // glow tracks its energy over a window (undefined until confident, never the
          // global glow that leaks across channels).
          let peak = 0; for (let i = 0; i < pcm.length; i++) { const a = Math.abs(pcm[i]); if (a > peak) peak = a; }
          const speakerName = channelBinder.nameForChannel(index, Date.now(), peak);
          post('audio', { index, pcm: Array.from(pcm), speakerName });
        },
      });
      gmeetCapture = capture;
      await capture.start();
      if (!live()) return;   // stop() stopped this capture
      // RECORDING tap — the combined meeting mix (all participants) → recording.v1
      // chunks → content → background → desktop (master.webm on stop). Independent of
      // the per-channel transcription capture above; best-effort, never blocks capture.
      // Mixed-lane (YouTube/Zoom/Teams) recording is the OFFSCREEN tab tee, not this.
      recordingTap = createRecordingTap({
        onChunk: (c) => { if (isCurrent()) post('recording-chunk', { seq: c.chunkSeq, isFinal: c.isFinal, mimeType: c.mimeType, base64: c.base64 }); return true; },
      });
      recordingTap.start().catch((e: any) => console.log(`${TAG} recording tap: ${e?.message || e}`));
    }

    post('capture-started', { streams: streamCount() });
    console.log(`${TAG} capture started with ${streamCount()} stream(s) (mic + participants)`);

    // Keep the panel's stream count live — the rescan discovers late joiners.
    countTimer = window.setInterval(() => {
      if (!isCurrent()) { stop(); return; }   // a newer instance took over — release capture
      if (running) post('capture-started', { streams: streamCount() });
    }, 5000);
  }

  function stop() {
    if (!running) return;
    running = false;
    if (speakers) { speakers.destroy(); speakers = null; (window as any).__vexaGmeetSpeakers = null; }
    if (zoomSpeakers) { zoomSpeakers.destroy(); zoomSpeakers = null; (window as any).__vexaZoomSpeakers = null; }
    if (zoomChat) { zoomChat.destroy(); zoomChat = null; (window as any).__vexaZoomChat = null; }
    if (teamsSpeakers) { teamsSpeakers.destroy(); teamsSpeakers = null; (window as any).__vexaTeamsSpeakers = null; }
    if (teamsChat) { teamsChat.destroy(); teamsChat = null; (window as any).__vexaTeamsChat = null; }
    if (recordingTap) { recordingTap.stop().catch(() => { /* */ }); recordingTap = null; }
    if (gmeetCapture) { gmeetCapture.stop(); gmeetCapture = null; }
    if (countTimer !== null) { clearInterval(countTimer); countTimer = null; }
    if (micStream) { release(micStream); micStream = null; }
    for (const ctx of contexts) { try { ctx.close(); } catch { /* ignore */ } }
    contexts.length = 0;
    console.log(`${TAG} capture stopped`);
    post('capture-stopped', {});
  }

  window.addEventListener('message', (event) => {
    if (event.source !== window) return;
    const data = event.data;
    if (!data || data.__vexaControl !== true) return;
    if (data.command === 'vexa-start') start();
    else if (data.command === 'vexa-stop') {
      stop();
      // On Zoom and Teams this only releases the microphone. The speaker hints ran before it
      // was opened (from page load) and the tab audio still needs them, so they come back.
      if (isCurrent() && !onHost(location.hostname, 'meet.google.com')) startSpeakerAttribution();
    }
  });

  // ── Telemetry: page-context diagnostics, posted every 5s ────────────────
  // PRIVACY: scrub() replaces every word of any DOM-derived free text with a
  // random word ON EXIT, so transcript/caption content never leaves the page
  // readable. Short speaker names pass through (attribution debugging needs
  // them); anything longer is randomized.
  function scrub(s: string): string {
    return s.replace(/\S+/g, (w) => Array.from({ length: Math.min(w.length, 8) },
      () => 'abcdefghijklmnopqrstuvwxyz'[Math.floor(Math.random() * 26)]).join(''));
  }
  function pageDiag(): any {
    const w = window as any;
    const gs = w.__vexaGmeetSpeakers ? (() => {
      try { const st = w.__vexaGmeetSpeakers.getState(); return { speakingNow: st.speakingNow ?? null, tilesSeen: st.tiles?.length }; }
      catch (e: any) { return { error: String(e?.message || e) }; }
    })() : null;
    const zs = w.__vexaZoomSpeakers ? (() => {
      try {
        const st = w.__vexaZoomSpeakers.getState();
        return {
          active: st.active,
          matchedSelector: st.matchedSelector,
          tiles: (st.tiles || []).slice(0, 10).map((t: any) => ({
            name: (t.name || '').length <= 40 ? t.name : scrub(t.name),
            speakingHints: t.speakingHints,
          })),
          survey: (st.survey || []).map((e: any) => ({
            cls: e.cls, aria: e.aria, text: (e.text || '').length <= 40 ? e.text : scrub(e.text),
          })),
        };
      } catch (e: any) { return { error: String(e?.message || e) }; }
    })() : null;
    return {
      host: location.hostname,
      frame: location.pathname.slice(0, 60),
      top: window === window.top,
      running,
      streams: streamCount(),
      micActive: !!micStream,
      injectedAudioEls: document.querySelectorAll('audio[data-vexa-injected]').length,
      mediaElsWithAudio: Array.from(document.querySelectorAll('audio, video')).filter((el: any) =>
        !el.paused && el.srcObject instanceof MediaStream && el.srcObject.getAudioTracks().length > 0).length,
      gmeetSpeakers: gs,
      zoomSpeakers: zs,
    };
  }
  const diagTimer = setInterval(() => { try { post('diag', { diag: pageDiag() }); } catch { /* never break capture */ } }, 5000);
  // DIAGNOSTIC PROBE (opt-in: localStorage.vexaDomProbe='1'): dump the live
  // audio↔tile co-location to confirm whether captured <audio> elements sit inside
  // the named/glowing tiles (direct map) or a separate pool (timing required).
  // Off by default — zero overhead in normal capture. Routed to the desktop.
  const probeTimer = setInterval(() => {
    try {
      if (!localStorage.getItem('vexaDomProbe')) return;
      const gs = (window as any).__vexaGmeetSpeakers;
      if (gs && isCurrent()) post('dom_probe', { probe: gs.probeDom() });
    } catch { /* */ }
  }, 3000);

  // Attribution runs from page load (not capture start): diagnostics see the
  // DOM state immediately, and Zoom's temporal naming is live before/without
  // capture. Idempotent — start() calls it again harmlessly.
  try { startSpeakerAttribution(); } catch (e: any) { console.log(`${TAG} attribution at load failed: ${e?.message}`); }

  // Registered teardown for the next instance's takeover (see top of IIFE).
  (window as any).__vexaInpageTeardown = () => {
    try { stop(); } catch { /* not running */ }
    if (diagTimer !== null) { clearInterval(diagTimer); }
    clearInterval(probeTimer);
    if (speakers) { speakers.destroy(); speakers = null; (window as any).__vexaGmeetSpeakers = null; }
    if (zoomSpeakers) { zoomSpeakers.destroy(); zoomSpeakers = null; (window as any).__vexaZoomSpeakers = null; }
    if (zoomChat) { zoomChat.destroy(); zoomChat = null; (window as any).__vexaZoomChat = null; }
    if (teamsSpeakers) { teamsSpeakers.destroy(); teamsSpeakers = null; (window as any).__vexaTeamsSpeakers = null; }
    if (teamsChat) { teamsChat.destroy(); teamsChat = null; (window as any).__vexaTeamsChat = null; }
    console.log(`${TAG} instance torn down (superseded)`);
  };

  post('inpage-ready', {});
  console.log(`${TAG} loaded`);
})();
