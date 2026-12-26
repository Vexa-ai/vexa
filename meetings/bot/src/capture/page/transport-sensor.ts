/**
 * In the page, the mixed lane on every platform: which RTP contributing sources are audible, each change sent to Node.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function startTransportSensor({ csrcInactiveMs }: { csrcInactiveMs: number }): void {
  const w = (globalThis as any) as Record<string, any>;
  // ── the transport sensor (mixed lane, EVERY platform) ────────────────────────────────────
  // RTP labels the server-side mix with the sources it mixed; the sensor turns that into turn
  // EDGES instead of the two inferences the lane makes today. It lives here rather than in a
  // platform branch because it has no platform vocabulary in it — a client that mixes
  // server-side reports contributing sources whatever its DOM looks like — and it reuses the
  // remote-audio hook's peer-connection registry, so it patches nothing and races nothing.
  // A page with no peer connections (the negative path, and the common one) yields zero
  // transitions and zero errors. The gmeet lane never reaches this branch: it captures each
  // participant separately and has no mix to disambiguate.
  if (w.VexaBrowserUtils?.createCsrcPoll && !w.__vexaCsrcPoll) {
    try {
      w.__vexaCsrcPoll = w.VexaBrowserUtils.createCsrcPoll({
        // DIAGNOSTIC ONLY: this crosses to the captured-signal tape + the counters. It is NOT
        // wired to __vexaSpeakerHint — an observation that quietly became a hint would change
        // speaker attribution while claiming to merely watch it.
        onTransition: (t: { csrc: number; active: boolean; tMs: number; audioLevel?: number; rtpTimestamp?: number }) =>
          w.__vexaCsrc?.(t.csrc, t.active, t.tMs, t.audioLevel, t.rtpTimestamp),
        onObservation: (o: Record<string, unknown>) => {
          w.logBot?.('[Csrc] observation ' + JSON.stringify(o));
          w.__vexaObservation?.('csrc', o, Date.now());
        },
        inactiveMs: csrcInactiveMs,
        log: (m: string) => w.logBot?.('[Csrc] ' + m),
      });
    } catch (e: any) {
      w.__vexaCsrcPoll = null;
      w.logBot?.('[Csrc] init failed — continuing without transport observation: ' + String(e));
    }
  } else if (!w.VexaBrowserUtils?.createCsrcPoll) {
    w.logBot?.('[Csrc] not in the browser bundle — continuing without transport observation');
  }
}
