/**
 * In the page, Zoom and Nextcloud Talk: each remote WebRTC track is captured on its own stable channel and named in
 * the page, through the same per-channel engine Google Meet uses.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export interface PerTrackArgs {
  isTeams: boolean;
  isZoom: boolean;
  botName?: string;
  /** Nextcloud Talk: the selectors of a participant's tile and of the name on it. */
  talkTiles: { tileSelector: string; nameSelector: string } | null;
  /** Zoom: tell the bot at every poll who is on the page and who of them is shown speaking, so that one person can be
   *  left out. The log then names nobody. */
  tellLit?: boolean;
}

export function startPerTrackCapture({ isTeams, isZoom, botName, talkTiles, tellLit }: PerTrackArgs): void {
  const w = (globalThis as any) as Record<string, any>;
  // ── The track→name resolver ──────────────────────────────────────────────────────────────
  // Zoom's remote audio is STABLE per participant: verified live that each speaker gets their OWN
  // WebRTC stream (a permanent channel here), appearing when they first become active and never
  // remapped or reused — 5 streams for 5 speakers, ch=3/ch=4 arriving only when the 4th/5th person
  // first spoke. The unreliable part is the NAME: Zoom's active-speaker DOM is a sticky dominant-
  // speaker spotlight (worse under screen-share) that lags/holds the wrong person. Attaching each
  // stable channel to the right name and DEFENDING it against that DOM is the resolver's whole job,
  // and it is the SAME job GmeetChannelBinder does for Meet's glow and TrackNamer for the Teams
  // CSRC spine — so, like both of those, it is a pure module (@vexa/zoom-capture,
  // createTrackNameResolver: vote · margin hysteresis · 1:1 by identity · purity co-hold · idle
  // release · self-exclusion · Speaker A/B/C) with goldens, bundled into VexaBrowserUtils. It is
  // NOT written here: an attribution algorithm inside a serialized page closure cannot be tested,
  // diffed against its two siblings, or replayed against a fixture, which is exactly why this lane
  // was the one lane with no offline evidence.
  if (talkTiles && w.VexaBrowserUtils?.createTileTrackNamer && !w.__vexaTrackNamer) {
    w.__vexaTrackNamer = w.VexaBrowserUtils.createTileTrackNamer({
      ...talkTiles,
      trackOf: (ch: number) => {
        for (const cap of (w.__vexaTrackCaps?.values() ?? []) as Iterable<any>) {
          if (cap.ch === ch) return cap.stream.getAudioTracks()[0];
        }
      },
      onBind: (ch: number, name: string): void => {
        w.logBot?.('[pertrack] bound ch=' + ch + ' → ' + name + ' (tile)');
        w.__vexaObservation?.('pertrack', { type: 'pertrack-bind', channel: ch, name, source: 'tile', tMs: Date.now() }, Date.now());
      },
    });
  }
  if (!w.__vexaTrackNamer) {
    const makeResolver = w.VexaBrowserUtils?.createTrackNameResolver;
    if (makeResolver) {
      w.__vexaTrackNamer = makeResolver({
        mode: isTeams ? 'additive' : 'exclusive',
        // The leak-proof backstop: our own tile can never become a remote channel's identity,
        // even in the window where the watcher's self marker is transiently absent.
        selfName: botName,
        onBind: (ch: number, name: string, votes: number): void => {
          // A FLIP (the resolver changing its mind about a channel) is a different event from a
          // first BIND and reads differently in a tape: the first is the algorithm working, the
          // second is it correcting a wrong name — which the per-channel lane cannot repaint, so
          // an unexplained flip rate is the symptom that would send us to the fixture.
          if (!w.__vexaTrackBound) w.__vexaTrackBound = new Map();
          const prev = w.__vexaTrackBound.get(ch);
          w.__vexaTrackBound.set(ch, name);
          w.logBot?.('[pertrack] bound ch=' + ch + (tellLit ? '' : ' → ' + name) + ' (' + votes + ' votes)');
          w.__vexaObservation?.('pertrack', {
            type: prev ? 'pertrack-flip' : 'pertrack-bind',
            channel: ch, name, previous: prev, votes, tMs: Date.now(),
          }, Date.now());
        },
      });
    } else {
      // Absence of an expected signal is itself a reportable state (P18/ADR-0010): without the
      // resolver every channel stays unnamed, which is a degraded run, not a broken one — so say
      // so as DATA and keep capturing.
      w.logBot?.('[pertrack] resolver unavailable — VexaBrowserUtils.createTrackNameResolver missing; channels stay unnamed');
      w.__vexaObservation?.('pertrack', { type: 'pertrack-resolver-absent', tMs: Date.now() }, Date.now());
    }
  }

  // ── Per-track capture: one 16 kHz PCM tap per remote track, each on its own stable channel ──
  // ONE shared AudioContext hosts every track's tap (Chromium hard-caps concurrent AudioContexts
  // at 6 — a per-track context would drop the 7th+ participant in a large meeting). Each track gets
  // its own ScriptProcessor on that context; callbacks share the page's main thread.
  // All tracks use one epoch-anchored monotonic page clock. Each frame is stamped at
  // callback time minus its duration; skipped callbacks cannot compress elapsed time.
  // Resolver hints and frame times remain on the same epoch timeline.
  // #1195 — the deaf-capture guard's presence oracle, on THIS lane too. The guard abstains
  // whenever it is never told about streams (orchestrator/aloneness/monitor.ts row 2: `streamsPresentAt === undefined`
  // → 'alone', i.e. no objection), so a capture branch that never calls __vexaStreamPresence
  // silently opts its platform OUT of the guard: a Zoom bot whose capture chain dies mid-meeting
  // could once again leave a LIVE meeting as completed(left_alone) — a recorded success, and
  // silent. The mixed branch walks __vexaMixStreamRefs; per-track walks the hook's own array and
  // counts the same bit — an audio track that is `live` and not `muted` (a remote track mutes
  // when packets stop arriving). Reported on every rescan INCLUDING the zero case, because zero
  // is what row 2 (the genuinely empty room) is made of.
  const reportPerTrackPresence = (): void => {
    let live = 0;
    for (const s of (w.__vexaCapturedRemoteAudioStreams || []) as Array<any>) {
      try {
        const tracks = s?.getAudioTracks ? s.getAudioTracks() : [];
        for (const t of tracks) {
          if (t && t.readyState === 'live' && t.muted !== true) { live++; break; }
        }
      } catch { /* a stream may have been torn down mid-walk */ }
    }
    try { w.__vexaStreamPresence?.(live); } catch { /* presence must never break capture */ }
  };
  // The lane's SHAPE as data (P18/ADR-0010), not only as a log line — the same reason
  // mix-topology exists, and the csrc-wiring test's own assertion: "the mix topology crossed as
  // DATA". N per-participant tracks behave nothing like one server mix, and the difference
  // decides how a tape may be read. Emitted on the first capture and on every CHANGE, so the
  // fixture carries the shape over time rather than one snapshot taken before everyone arrived.
  const reportPerTrackTopology = (): void => {
    const n = w.__vexaTrackCaps ? w.__vexaTrackCaps.size : 0;
    if (w.__vexaTrackTopology === n) return;
    w.__vexaTrackTopology = n;
    w.__vexaObservation?.('pertrack', { type: 'pertrack-topology', streams: n, tMs: Date.now() }, Date.now());
  };
  const setupPerTrack = (): void => {
    reportPerTrackPresence();
    if (!w.__vexaTrackCtx) {
      // Created before the first track so an empty room can report ready (#866). Best-effort:
      // a page without AudioContext must still get the active-speaker watcher below.
      try {
        w.__vexaTrackCtx = new (globalThis as any).AudioContext({ sampleRate: 16000 });
      } catch (e: any) {
        w.logBot?.('[pertrack] audio context unavailable: ' + String(e));
        return;
      }
      w.__vexaTrackCtx.resume?.();
      w.__vexaTrackEpochMs = Date.now() - performance.now();
      w.__vexaTrackCaps = new Map();
      w.__vexaTrackNextCh = 0;
      void w.__vexaTracksRestarted?.();                    // channel numbers begin again
      void w.__vexaRemoteAudioReady?.();
      w.logBot?.('[pertrack] remote-audio ready (capture context attached)');
    }
    const streams = (w.__vexaCapturedRemoteAudioStreams || []) as Array<{ id: string }>;
    if (!streams.length) return;
    const ctx = w.__vexaTrackCtx;
    const SR = 16000, SILENCE = 0.005;
    for (const s of streams) {
      if (!s || w.__vexaTrackCaps.has(s.id)) continue;
      const ch: number = w.__vexaTrackNextCh++;
      try {
        const src = ctx.createMediaStreamSource(s);
        const proc = ctx.createScriptProcessor(4096, 1, 1);
        let lastFrameEndMs: number | undefined;
        let lastGapReportMs = -Infinity;
        proc.onaudioprocess = (e: any): void => {
          const input = e.inputBuffer.getChannelData(0) as Float32Array;
          const frameMs = (input.length / SR) * 1000;
          const frameEndMs = w.__vexaTrackEpochMs + performance.now();
          const ts = frameEndMs - frameMs;
          // Callback delivery approximates capture time; it cannot reconstruct audio
          // lost upstream. Report discontinuities before silence gating so they remain
          // distinguishable from a participant simply not speaking.
          const gapMs = lastFrameEndMs === undefined ? 0 : ts - lastFrameEndMs;
          if (gapMs > 1000 && frameEndMs - lastGapReportMs >= 10000) {
            w.__vexaObservation?.('pertrack', { type: 'capture-clock-gap', channel: ch, gapMs, frameMs, tMs: ts }, ts);
            lastGapReportMs = frameEndMs;
          }
          lastFrameEndMs = frameEndMs;
          let maxVal = 0;
          for (let i = 0; i < input.length; i++) { const a = Math.abs(input[i]); if (a > maxVal) maxVal = a; }
          if (maxVal <= SILENCE) return;                   // gate silence (as the mix path did)
          w.__vexaTrackNamer?.markHot?.(ch, ts, maxVal);    // peak energy → the dominant-slot ranking
          const name = w.__vexaTrackNamer?.resolve(ch, ts);
          const arr = Array.from(input);                   // copy — the input buffer is reused
          // An UNBOUND channel deliberately crosses with NO name, not with its Speaker A/B/C
          // label: the per-channel lane opens such a turn UNKNOWN and RENAMES it in place the
          // moment the resolver binds (gmeet-pipeline's onset-adopt). Handing it a label instead
          // would make that turn already-named, so the real name would arrive as a rotation and
          // SPLIT one person's turn in two. The label is what a reader should see for a channel
          // that never earns a name; carrying it to the transcript needs the retroactive repaint
          // the transport spine has (stable speaker_key) and the per-channel lane does not — the
          // Commit-B follow-up. Until then it is reported as data on the bind observations.
          if (name) w.__vexaNamedAudioData(ch, name, arr, ts);
          else w.__vexaPerSpeakerAudioData(ch, arr, ts);
        };
        src.connect(proc);
        proc.connect(ctx.destination);                     // pull the processor (it outputs silence)
        w.__vexaTrackCaps.set(s.id, { ch, src, proc, stream: s });
        w.logBot?.('[pertrack] capturing ch=' + ch + ' (' + w.__vexaTrackCaps.size + ' track(s))');
        reportPerTrackTopology();
        w.__vexaRemoteAudioReady?.();
      } catch (e: any) {
        // A track we could not tap is a participant we cannot hear — a fault, and one that only
        // this line ever sees. It crosses as data for the same reason the watcher's no-signal
        // observation does: absence of an expected signal is itself a reportable state.
        w.logBot?.('[pertrack] track setup failed ch=' + ch + ': ' + String(e));
        w.__vexaObservation?.('pertrack', { type: 'pertrack-capture-failed', channel: ch, error: String(e), tMs: Date.now() }, Date.now());
      }
    }
  };
  setupPerTrack();
  w.__vexaMixRescan = (globalThis as any).setInterval(setupPerTrack, 2000); // pick up late-joining tracks
  // Zoom's active-speaker DOM watcher — the WHO signal the resolver correlates with per-track energy
  // (also teed to __vexaSpeakerHint for telemetry; the pipeline's recordHint is a no-op on this lane).
  if (isZoom && w.VexaBrowserUtils?.createZoomSpeakers && !w.__vexaZoomSpeakers) {
    let lastActive: string | null = null;
    w.__vexaZoomSpeakers = w.VexaBrowserUtils.createZoomSpeakers({
      selfName: botName,
      log: tellLit ? undefined : (m: string) => w.logBot?.('[ZoomSpeakers] ' + m),
      onScan: tellLit ? (lit: string[], unnamed: number, tiles: string[]) => {
        // On the clock of the frames, which a correction of the wall clock does not move.
        void w.__vexaLit?.(lit, unnamed, tiles, w.__vexaTrackCtx ? w.__vexaTrackEpochMs + performance.now() : Date.now());
      } : undefined,
      onSpeakerChange: (name: string | null) => {
        const tMs = Date.now();
        // The next speaker may be somebody the bot no longer notes, so the end of this turn is told by itself.
        if (tellLit && lastActive && name && name !== lastActive) w.__vexaSpeakerHint?.(lastActive, tMs, true);
        if (name) { w.__vexaTrackNamer?.onSpeak(name, tMs, false); w.__vexaSpeakerHint?.(name, tMs, false); }
        else if (lastActive) { w.__vexaTrackNamer?.onSpeak(lastActive, tMs, true); w.__vexaSpeakerHint?.(lastActive, tMs, true); }
        lastActive = name;
      },
    });
  }
}
