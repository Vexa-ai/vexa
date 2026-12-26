/**
 * In the page, Teams and Jitsi: the remote audio is combined into one stream and sent to Node as mixed
 * frames; the mixed lane separates the speakers again.
 *
 * TODO(jitsi): give each participant a channel of their own, as on Zoom (`per-track.ts`). Here the remote
 * tracks of a Jitsi call are joined into one stream, and a model separates the speakers again in Node. First
 * show on a live call that a track stays one participant's from start to end. Until then overlapping speech
 * and speaker names on Jitsi are expected to be weaker than they could be; the difference is not measured.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export interface MixArgs {
  isTeams: boolean;
  /** How long to wait for the server mix before capturing every track instead. */
  mainAudioGraceMs: number;
  /** How long a picked mix may stay wholly silent before it is abandoned for every track. */
  mainAudioSilenceMs: number;
  mainAudioEnergyRms: number;
}

export function startMixedCapture({ isTeams, mainAudioGraceMs, mainAudioSilenceMs, mainAudioEnergyRms }: MixArgs): void {
  const w = (globalThis as any) as Record<string, any>;
  // ── MIXED lane (Teams/Jitsi): one combined stream, pyannote re-separates speakers ──
  // Kept until each platform's per-track topology is witnessed live (see the split note above): a
  // Teams slot-remap OR a single mixed stream would defeat per-track, and the mix + pyannote is robust
  // to both. Teams delivers the COMPLETE meeting audio as a single server-side mix whose track id is
  // prefixed "mainAudio" — witnessed live: the standard web client receives exactly ONE audio receiver.
  // The bot is ALSO handed a redundant track (e.g. a dominant-speaker copy) whose audio is already
  // inside that mix; combining both double-feeds every word to the transcriber → repeated words. So on
  // Teams mix ONLY the mainAudio track. Jitsi keeps combining all tracks (its topology isn't witnessed).

  // #1192 — report how many connected remote streams are LIVE and carrying data, every rescan.
  // `__vexaMixSeen` cannot answer this: it is a monotonic id ledger (dedupe for the connect
  // loop), so it counts streams EVER connected — crossing that number would leave a bot that
  // once saw a participant unable to resolve left_alone for the rest of the meeting. This walks
  // the connected stream objects instead and counts the ones whose audio track is `live` and
  // not `muted` (a remote track mutes when packets stop arriving). Node-side the count is
  // sticky over a staleness window, so the DTX gap between talk spurts cannot read as an
  // empty room.
  //
  // Before anything is connected the walk covers the streams the page HAS: ready is latched
  // without a stream, so "nothing connected yet" must not read as "nobody here".
  const reportStreamPresence = (): void => {
    let live = 0;
    let held = 0;   // tracks that exist, muted or not: a call in which nobody speaks still has one
    const connected = (w.__vexaMixStreamRefs || []) as Array<any>;
    const known = connected.length ? connected : (w.__vexaCapturedRemoteAudioStreams || []) as Array<any>;
    for (const s of (w.__vexaCapturedRemoteAudioStreams || []) as Array<any>) {
      try { if (s.getAudioTracks().some((t: any) => t?.readyState === 'live')) held++; } catch { /* torn down mid-walk */ }
    }
    for (const s of known) {
      try {
        const tracks = s?.getAudioTracks ? s.getAudioTracks() : [];
        for (const t of tracks) {
          if (t && t.readyState === 'live' && t.muted !== true) { live++; break; }
        }
      } catch { /* a stream may have been torn down mid-walk */ }
    }
    const quiet = w.__vexaQuietAt != null && performance.now() - w.__vexaQuietAt < 3000;
    w.__vexaQuietAt = null;
    try { w.__vexaStreamPresence?.(live, quiet, held); } catch { /* presence must never break capture */ }
  };
  // Keep the chain itself alive. The contexts can fail to start, or be suspended for good when the
  // audio device fails, and the page's elements stop playing with it: nothing throws, no frame
  // comes. Drop a chain that stands still; the rest of this rescan makes a new one over the same
  // streams, without an output device on every other attempt.
  const superviseMix = (): void => {
    const u = w.VexaBrowserUtils;
    if (u?.playbackFailed?.()) {
      if (!w.__vexaMixRecovering) w.logBot?.('[mixed] the page stopped playing remote audio — starting it again');
      w.__vexaMixRecovering = true;
      void u.revivePlayback?.();   // tried again on every rescan until it plays
    }
    if (!w.__vexaMixCtx || !u?.createMixWatch) return;
    const watch = (w.__vexaMixWatch = w.__vexaMixWatch || u.createMixWatch());
    const cap = typeof w.__vexaMixedCapture?.idleMs === 'function' ? w.__vexaMixedCapture : null;
    const v = watch.check(w.__vexaMixCtx, cap);
    if (v.verdict === 'running' && w.__vexaMixRecovering && !u.playbackFailed?.()) {
      w.__vexaMixRecovering = false;
      w.logBot?.('[mixed] capture is running again');
      w.__vexaObservation?.('mixed', { type: 'capture-recovered', tMs: Date.now() }, Date.now());
      // The bot could not hear until now, so the silence window starts again from here.
      Promise.resolve(w.__vexaRemoteAudioReady?.()).catch(() => { /* page closing */ });
    }
    if (v.verdict !== 'stalled') return;
    w.__vexaMixRecovering = true;
    const { verdict: _verdict, ...detail } = v;
    const observation = { type: 'capture-stalled', ...detail, framesSeen: w.__vexaMixFrames || 0, attempt: watch.rebuilds + 1, tMs: Date.now() };
    w.logBot?.('[mixed] capture chain stands still — replacing it ' + JSON.stringify(observation));
    w.__vexaObservation?.('mixed', observation, Date.now());
    try { cap?.stop?.(); } catch { /* best-effort */ }
    try { w.__vexaMixCtx.close?.()?.catch?.(() => { /* already closed */ }); } catch { /* best-effort */ }
    w.__vexaMixCtx = null;
    w.__vexaMixDest = null;
    w.__vexaMixStreamRefs = [];
    w.__vexaMixNodes = null;
    w.__vexaStreamProbes = null;
    w.__vexaMixedCapture = null;
    w.__vexaMixTopology = 0;
    w.__vexaMixCaptureStartedMs = null;   // time spent deaf says nothing about the picked stream
    watch.rebuilt();
    w.__vexaMixDeviceless = watch.rebuilds % 2 === 1;
  };
  // Readiness (#866): `left_alone` fails closed until capture reports ready. Ready means the
  // mix destination exists, so capture could hear; it does not wait for a stream or a frame,
  // because an empty room has neither and must still reach the silence window. Capture start
  // reports ready again below, which re-arms the window from that moment.
  //
  // Creating the AudioContext is best-effort: the speaker watchers below do not depend on it.
  const ensureMixDestination = (): boolean => {
    if (w.__vexaMixDest) return true;
    try {
      if (!w.__vexaMixCtx) {
        const AC = (globalThis as any).AudioContext || (globalThis as any).webkitAudioContext;
        const made = w.VexaBrowserUtils?.newCaptureContext?.(16000, !!w.__vexaMixDeviceless);
        if (!made && typeof AC !== 'function') throw new Error('AudioContext unavailable');
        w.__vexaMixCtx = made ?? new AC({ sampleRate: 16000 });
        w.__vexaMixCtx.resume?.()?.catch?.(() => { /* the watch sees a context that does not run */ });
      }
      w.__vexaMixDest = w.__vexaMixCtx.createMediaStreamDestination();
      w.__vexaMixSeen = new Set();   // a new destination has no stream attached yet
      w.__vexaMixNodes = new Map();  // stream id → the source node feeding the destination
      return true;
    } catch (e) {
      w.logBot?.('[mixed] mix destination unavailable: ' + String(e));
      return false;
    }
  };
  const setupMix = (): void => {
    reportStreamPresence();
    superviseMix();
    if (!ensureMixDestination()) return;
    if (!w.__vexaRemoteAudioReadyLatched) {
      w.__vexaRemoteAudioReadyLatched = true;
      void w.__vexaRemoteAudioReady?.();
      w.logBot?.('[mixed] remote-audio ready (mix destination attached)');
    }
    let streams = (w.__vexaCapturedRemoteAudioStreams || []) as Array<any>;
    if (isTeams && streams.length) {
      // selectTeamsMixStreams (bundled via VexaBrowserUtils) prefers the server mix and FAILS OPEN
      // if it never appears — see its doc for why an unconditional preference is the more
      // dangerous bug. Kept out of this callback so the page and its unit test run one
      // implementation; a hand-copied twin here would drift from the test on the first edit.
      const select = w.VexaBrowserUtils?.selectTeamsMixStreams;
      if (select) {
        // PRESENCE IS NOT LIVENESS. A mainAudio track that appears and then carries pure silence
        // passes the absence check forever, so the bot captures nothing while the real tracks sit
        // mirrored and unused — and the lane's own csrc→pyannote watchdog cannot rescue it,
        // because that demotion needs ENERGETIC audio to fire. Latch the verdict (so the pick
        // cannot oscillate as the fallback's own audio arrives) and keep reporting it, until the
        // mix's own stream is heard again.
        const choose = (): any => select(streams, {
          firstMissMs: w.__vexaTeamsNoMainSince ?? null,
          nowMs: Date.now(),
          graceMs: mainAudioGraceMs,
          mainAudioSilent: !!w.__vexaTeamsMainAudioDead,
          mainAudioCapturedMs: w.__vexaMixCaptureStartedMs ? Date.now() - w.__vexaMixCaptureStartedMs : 0,
        });
        let sel = choose();
        const main = (sel.main || []) as Array<any>;
        // Each stream's own level, sampled on every rescan by an analyser that feeds nothing: whether the
        // tracks left out of the mix carry sound, and whether a mix that was given up speaks again.
        const probeMs = (s: any): number => {
          const ctx = w.__vexaMixCtx;
          if (!s?.id || typeof ctx?.createAnalyser !== 'function') return 0;
          try {
            const probes = (w.__vexaStreamProbes = w.__vexaStreamProbes || new Map()) as Map<string, any>;
            let probe = probes.get(s.id);
            if (!probe) {
              const analyser = ctx.createAnalyser();
              analyser.fftSize = 2048;
              const source = ctx.createMediaStreamSource(s);
              source.connect(analyser);
              probes.set(s.id, probe = { analyser, source, buf: new Float32Array(analyser.fftSize) });
            }
            probe.analyser.getFloatTimeDomainData(probe.buf);
            let sum = 0;
            for (let i = 0; i < probe.buf.length; i++) sum += probe.buf[i] * probe.buf[i];
            const loud = probe.buf.length && Math.sqrt(sum / probe.buf.length) >= mainAudioEnergyRms;
            return loud ? (probe.buf.length / (ctx.sampleRate || 16000)) * 1000 : 0;
          } catch { return 0; }
        };
        // A stream that has left the call takes its probe with it.
        const probes = w.__vexaStreamProbes as Map<string, any> | undefined;
        if (probes) {
          const present = new Set(streams.map((s: any) => s?.id));
          for (const [id, probe] of [...probes]) {
            if (present.has(id)) continue;
            try { probe.source?.disconnect?.(); } catch { /* already gone */ }
            probes.delete(id);
          }
        }
        if (!w.__vexaTeamsMainAudioDead && main.length) {
          for (const s of streams) if (!main.includes(s)) w.__vexaMixOthersEnergeticMs = (w.__vexaMixOthersEnergeticMs || 0) + probeMs(s);
        }
        if (w.__vexaTeamsMainAudioDead && main.some((s) => probeMs(s) > 0)) {
          // The mix speaks after all: it is the one stream again, and the tracks added beside it are let go below.
          w.__vexaTeamsMainAudioDead = false;
          w.__vexaMixOthersEnergeticMs = 0;
          w.logBot?.('[mixed] MAIN-AUDIO BACK — the given-up mix carries sound again; capturing it alone');
          w.__vexaObservation?.('mixed', { type: 'main-audio-back', platform: 'teams', tMs: Date.now() }, Date.now());
          sel = choose();
        }
        const provedSilent = w.VexaBrowserUtils?.mainAudioProvedSilent;
        if (!w.__vexaTeamsMainAudioDead && provedSilent?.({
          captureStartedMs: w.__vexaMixCaptureStartedMs ?? null,
          energeticMs: w.__vexaMixEnergeticMs || 0,
          othersEnergeticMs: w.__vexaMixOthersEnergeticMs || 0,
          nowMs: Date.now(),
          silenceMs: mainAudioSilenceMs,
        })) {
          w.__vexaTeamsMainAudioDead = true;
          // SAY IT. The counters showed a healthy-looking bot for the whole of one meeting while it
          // captured nothing; the only trace was a number nobody was reading. A capture that
          // has proved dead is a typed observation, so it lands in the tape beside the silence
          // it is describing and a replay can find it without a human noticing first.
          w.logBot?.('[mixed] MAIN-AUDIO ABSENT — the picked mix produced no sound; falling back to every track');
          w.__vexaObservation?.('mixed', {
            type: 'main-audio-absent',
            platform: isTeams ? 'teams' : 'mixed',
            capturedMs: w.__vexaMixCaptureStartedMs ? Date.now() - w.__vexaMixCaptureStartedMs : 0,
            energeticMs: w.__vexaMixEnergeticMs || 0,
            framesSeen: w.__vexaMixFrames || 0,
            silenceMs: mainAudioSilenceMs,
            tMs: Date.now(),
          }, Date.now());
          sel = choose();
        }
        w.__vexaTeamsMixOutcome = sel.outcome;
        if (sel.outcome === 'main-audio') { w.__vexaTeamsNoMainSince = null; }
        else { w.__vexaTeamsNoMainSince = w.__vexaTeamsNoMainSince || Date.now(); }
        // Re-emitted on EVERY falling-back rescan, deliberately: the latched one-shot warning it
        // replaces meant a bot capturing the wrong thing said so once and looked healthy after.
        if (sel.observation) {
          w.logBot?.('[mixed] observation ' + JSON.stringify(sel.observation));
          w.__vexaObservation?.('mixed', sel.observation, Date.now());
        }
        streams = sel.streams;
      }
    }
    if (!streams.length) return;
    // How many streams the mix is built from is a FACT about the meeting's topology, not a
    // log line: one server-side mix behaves nothing like N per-participant tracks, and the
    // difference decides how a tape may be read. Emitted on the first mix and again on every
    // CHANGE (a late track joining), so the tape carries the shape over time rather than one
    // snapshot taken before everyone arrived.
    const reportTopology = (): void => {
      const n = w.__vexaMixSeen ? w.__vexaMixSeen.size : 0;
      if (w.__vexaMixTopology === n) return;
      w.__vexaMixTopology = n;
      w.__vexaObservation?.('mixed', { type: 'mix-topology', streams: n, tMs: Date.now() }, Date.now());
    };
    // While the mix alone is captured, a track connected beside it earlier (before the mix arrived, or while it
    // was given up) is let go: its audio is already inside the mix.
    if (isTeams && w.__vexaTeamsMixOutcome === 'main-audio') {
      const keep = new Set(streams.map((s: any) => s?.id));
      const refs = (w.__vexaMixStreamRefs || []) as Array<any>;
      let letGo = 0;
      for (const id of [...w.__vexaMixSeen]) {
        if (keep.has(id)) continue;
        letGo++;
        try { w.__vexaMixNodes?.get(id)?.disconnect?.(); } catch { /* already gone */ }
        w.__vexaMixNodes?.delete(id);
        w.__vexaMixSeen.delete(id);
        const at = refs.findIndex((s) => s?.id === id);
        if (at >= 0) refs.splice(at, 1);
        w.logBot?.('[mixed] let go of a stream the mix already carries');
      }
      if (letGo) {
        // What was heard so far came partly from the streams let go: the mix is judged afresh on its own sound.
        w.__vexaMixEnergeticMs = 0;
        w.__vexaMixOthersEnergeticMs = 0;
        w.__vexaMixCaptureStartedMs = Date.now();
      }
      reportTopology();
    }
    for (const s of streams) {
      if (!s || w.__vexaMixSeen.has(s.id)) continue;
      try {
        const node = w.__vexaMixCtx.createMediaStreamSource(s);
        node.connect(w.__vexaMixDest);
        (w.__vexaMixNodes = w.__vexaMixNodes || new Map()).set(s.id, node);
        w.__vexaMixSeen.add(s.id);
        (w.__vexaMixStreamRefs = w.__vexaMixStreamRefs || []).push(s);
        w.logBot?.('[mixed] connected remote stream ' + w.__vexaMixSeen.size);
        reportTopology();
      } catch { /* a stream may not be connectable yet */ }
    }
    if (!w.__vexaMixedCapture && w.__vexaMixSeen.size && w.VexaBrowserUtils?.createMixedAudioCapture) {
      w.__vexaMixedCapture = true; // guard re-entry while the async create resolves
      // Meter the mix as it is captured: the silence verdict above needs to know whether the
      // stream we PICKED ever carried sound, and this callback is the only place that sees it.
      const meterAndForward = (pcm: Float32Array, tsMs?: number): void => {
        if (w.__vexaMixCaptureStartedMs === undefined || w.__vexaMixCaptureStartedMs === null) {
          w.__vexaMixCaptureStartedMs = Date.now();
        }
        // Frames seen at all — the difference between a mix that is QUIET and one that is not
        // there. Both end in the same fallback, but a fixture should not have to infer which.
        w.__vexaMixFrames = (w.__vexaMixFrames || 0) + 1;
        let sum = 0;
        for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
        if (pcm.length && Math.sqrt(sum / pcm.length) >= mainAudioEnergyRms) {
          w.__vexaMixEnergeticMs = (w.__vexaMixEnergeticMs || 0) + (pcm.length / 16000) * 1000;
        }
        // Stamp each frame with the ACCUMULATED-AUDIO-TIME clock the capture provides (tsMs = the
        // wall-clock of the audio the frame HOLDS — anchor + samples/rate — on the page clock, the same
        // domain as the hints' tMs). Passing that through (not Node RECEIPT time, and not Date.now() at
        // callback time which still carries the ~256ms ScriptProcessor buffer latency) is what lets the
        // speaker-hint binder align frames to hints; without it ~3/4 of hints missed → misattribution.
        w.__vexaPerSpeakerAudioData(0, Array.from(pcm), tsMs);
      };
      // The capture's own lines go to the bot log: "capture clock re-anchored +N ms (audio lost
      // upstream)" is the only place a meeting says how much audio the browser dropped.
      Promise.resolve(w.VexaBrowserUtils.createMixedAudioCapture(w.__vexaMixDest.stream, meterAndForward,
        {
          log: (m: string) => w.logBot?.(`[mixed] ${m}`),
          deviceless: !!w.__vexaMixDeviceless,
          quietReceiver: isTeams ? {
            streams: w.__vexaMixStreamRefs,
            notify: () => { w.__vexaQuietAt = performance.now(); },
          } : undefined,
        }))
        .then((cap: any) => {
          w.__vexaMixedCapture = cap;
          // THE CLOCK STARTS WHEN CAPTURE STARTS, NOT WHEN AUDIO ARRIVES.
          //
          // The silence guard must not depend on the very thing it exists to detect the absence
          // of. Started here, elapsed time is measured against capture being ALIVE, so a picked
          // track that delivers NOTHING still arms the capture-all fallback: a mix that carries
          // no frames at all and a mix that carries silent frames reach the same verdict.
          //
          // Anchoring the clock in the PCM callback instead would make absence-of-frames
          // invisible — no callback, no start time, and every rescan reading "nothing captured
          // yet, so not evidence of silence" while the meeting produces no transcript at all.
          // Silence-with-frames is unaffected either way: it sets energeticMs > 0 and exits early.
          if (w.__vexaMixCaptureStartedMs === undefined || w.__vexaMixCaptureStartedMs === null) {
            w.__vexaMixCaptureStartedMs = Date.now();
          }
          return cap?.start?.();
        })
        .then(async () => {
          // A replaced chain has to prove that it runs first: superviseMix says when it does.
          if (!w.__vexaMixWatch?.rebuilds) await w.__vexaRemoteAudioReady?.();
          w.logBot?.('[mixed] capture started over ' + w.__vexaMixSeen.size + ' stream(s)');
        })
        .catch((e: any) => { w.__vexaMixedCapture = null; w.logBot?.('[mixed] capture start failed: ' + String(e)); });
    }
  };
  setupMix();
  w.__vexaMixRescan = (globalThis as any).setInterval(setupMix, 2000); // pick up late-arriving tracks
}

/** Drop the mixed capture so that the next rescan creates it again over the same mix. False when there is no rescan:
 *  another lane, or a bridge already torn down. */
export function requestMixedCaptureRestart(): boolean {
  const w = (globalThis as any) as Record<string, any>;
  if (!w.__vexaMixRescan) return false;   // not the mixed lane (or the bridge is already torn down)
  try {
    if (w.__vexaMixedCapture && typeof w.__vexaMixedCapture.stop === 'function') w.__vexaMixedCapture.stop();
  } catch { /* best-effort: the guard re-runs if this did not take */ }
  w.__vexaQuietAt = null;
  w.__vexaMixedCapture = null;            // the rescan re-creates it (and re-signals ready)
  w.logBot?.('[mixed] capture restart requested (deaf-capture guard)');
  return true;
}
