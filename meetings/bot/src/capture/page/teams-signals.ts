/**
 * In the page, Teams: who is speaking, which the mixed audio cannot carry, and which codec that audio arrived in.
 *
 * A watcher's diagnostics are observations and never become a hint.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function startTeamsSignals({ botName }: { botName?: string }): void {
  const w = (globalThis as any) as Record<string, any>;
  // Which codec the meeting's audio actually arrived in (getStats on the hooked peer
  // connections). A join where Teams decodes in its own codec reads `audio/L16` with 0 decoded
  // samples; logged with the codec guard's counters so a silent recording names its cause.
  // Observation only — nothing here restarts or reroutes capture.
  if (w.VexaBrowserUtils?.startInboundCodecWatch && !w.__vexaCodecWatch) {
    try {
      w.__vexaCodecWatch = w.VexaBrowserUtils.startInboundCodecWatch({
        log: (m: string) => w.logBot?.(m),
        onObservation: (o: Record<string, unknown>) => w.__vexaObservation?.('teams-codec', o, Date.now()),
      });
    } catch (e: any) {
      w.__vexaCodecWatch = null;
      w.logBot?.('[TeamsCodec] watch init failed — continuing without codec observation: ' + String(e));
    }
  }
  // Teams contributes the WHO signal the mixed audio can't carry: the voice-level
  // "blue-square" outline watcher (@vexa/teams-capture — the SAME module the desktop
  // extension runs) emits debounced speaking start/stop per participant; each crosses
  // to the Node side as a speaker hint (epoch tMs) and the pipeline stamps the
  // platform's 'dom-outline' kind at its wiring seam.
  if (w.VexaBrowserUtils?.createTeamsSpeakers && !w.__vexaTeamsSpeakers) {
    w.__vexaTeamsSpeakers = w.VexaBrowserUtils.createTeamsSpeakers({
      selfName: botName,
      log: (m: string) => w.logBot?.('[TeamsSpeakers] ' + m),
      onSpeaking: (name: string, _id: string, isEnd: boolean, tMs: number) =>
        w.__vexaSpeakerHint?.(name, tMs, isEnd),
      // Typed producer DIAGNOSTICS — signal-absent / indicator-fired /
      // indicator-silent / name-unresolved. They are logged, never turned
      // into a hint: a diagnostic that becomes a name is a fabricated name.
      onObservation: (o: Record<string, unknown>) => {
        // The log says that a name was read, never which: the observation itself carries it.
        w.logBot?.('[TeamsSpeakers] observation ' + JSON.stringify('name' in o ? { ...o, name: Boolean(o.name) } : o));
        w.__vexaObservation?.('teams-speakers', o, Date.now());
      },
      onParticipant: (name: string) => { void w.__vexaParticipantSeen?.(name); },
      onRosterScan: (scan: Record<string, unknown>) => { w.__vexaRosterScan?.(scan); },
    });
    // Coverage + liveness of the WHO signal, alongside the hint counters.
    // The failure this exists for was silent: 3 of 4 tiles unobservable and
    // zero speaking transitions, with nothing in the logs saying so.
    w.__vexaTeamsHealthTimer = (globalThis as any).setInterval(() => {
      try {
        const h = w.__vexaTeamsSpeakers?.health?.();
        if (h) {
          w.logBot?.(
            `[TeamsSpeakers] health found=${h.found} observable=${h.observable} `
            + `named=${h.named} name-unresolved=${h.nameUnresolved} transitions=${h.transitions}`,
          );
        }
      } catch { /* observability must never break capture */ }
      try {
        const c = w.__vexaTeamsCaptions?.health?.();
        if (c) {
          w.logBot?.(
            `[TeamsCaptions] health present=${c.present} wrapper=${c.wrapperSelector ?? 'none'} `
            + `authors=${c.authors} texts=${c.texts} emitted=${c.emitted} unresolved=${c.unresolved} self=${c.self}`,
          );
        }
      } catch { /* observability must never break capture */ }
    }, 30_000);
  }
  // Teams live captions — a SECOND, independent attribution source, read only when the
  // meeting already has captions on. We never switch them on: clicking meeting UI mid-join
  // is how joins break, and this iteration buys observation, not behaviour. Everything about
  // it is best-effort — an init throw is caught, logged ONCE, and the bot carries on exactly
  // as it does today. The one thing the first live meeting must answer is whether the 0.10
  // selectors still match, which is why captions-found / captions-absent are logged.
  if (w.VexaBrowserUtils?.createTeamsCaptions && !w.__vexaTeamsCaptions) {
    try {
      w.__vexaTeamsCaptions = w.VexaBrowserUtils.createTeamsCaptions({
        selfName: botName,
        log: (m: string) => w.logBot?.('[TeamsCaptions] ' + m),
        // DIAGNOSTIC ONLY: this crosses to the captured-signal tape + the log. It is NOT
        // wired to __vexaSpeakerHint — a caption that quietly became a hint would change
        // speaker attribution while claiming to observe it.
        onCaption: (c: { speaker: string; text: string; tMs: number; stable: boolean }) =>
          w.__vexaTeamsCaption?.(c.speaker, c.text, c.tMs, c.stable),
        onObservation: (o: Record<string, unknown>) => {
          w.logBot?.('[TeamsCaptions] observation ' + JSON.stringify(o));
          w.__vexaObservation?.('teams-captions', o, Date.now());
        },
      });
    } catch (e: any) {
      w.__vexaTeamsCaptions = null;
      w.logBot?.('[TeamsCaptions] init failed — continuing without captions: ' + String(e));
    }
  } else if (!w.VexaBrowserUtils?.createTeamsCaptions) {
    w.logBot?.('[TeamsCaptions] not in the browser bundle — continuing without captions');
  }
}
