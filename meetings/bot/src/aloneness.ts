/** Active-phase aloneness derived from the remote-audio signal. */
import type { AlonenessSource } from './ports.js';

export const DEFAULT_ALONE_SILENCE_WINDOW_MS = 10 * 60 * 1000;
export const DEFAULT_ALONENESS_POLL_MS = 1_500;
/** Presence floor for a DELIVERED remote frame — deliberately 0 (arrival is the signal).
 *
 *  Capture is the single silence oracle: the page emits a frame only when its PEAK sample exceeds
 *  its own gate (`mixed-audio.ts` / `gmeet-capture.ts`, 0.005), and the activity tap sits on the
 *  Node side of that gate (`capture-bridge.ts:289,298`). So every frame that reaches this seam has
 *  ALREADY proven it carries audio — and was sent to STT and transcribed on that basis.
 *
 *  Re-testing such a frame with RMS (always ≤ peak; for speech 3–5× lower) against the SAME 0.005
 *  could only ever REJECT audio the capture gate accepted — never admit anything it refused. It was
 *  a pure false-negative generator: a participant speaking quietly was transcribed while counting as
 *  silence toward `left_alone`, so the bot could leave a meeting it could hear. #850 measured 23.3%
 *  of frames in one real fixture sitting in exactly that peak-passes/RMS-fails band.
 *
 *  A cost decision ("don't pay Whisper for near-silence") is not a presence decision. Only a frame
 *  carrying no energy at all is silence here; anything the capture gate delivered is someone. */
export const REMOTE_AUDIO_ENERGY_FLOOR = 0;
/** How long a page-side stream-presence report stays trustworthy. Beyond it the presence signal is
 *  treated as UNKNOWN and aloneness behaves exactly as it did before the deaf guard existed — a
 *  page whose rescan loop died must not be able to hold a bot open on a stale "streams connected". */
export const DEFAULT_STREAM_PRESENCE_STALENESS_MS = 30_000;
/** How long a page-side roster scan stays trustworthy. Teams rescans every 5 s, so beyond this the scan
 *  loop is dead and the roster is UNKNOWN, not empty. */
export const DEFAULT_ROSTER_STALENESS_MS = 30_000;
/** How often a persisting capture-fault re-states itself in the log (it is a live incident, not a
 *  one-shot event: a bot that has been deaf for 40 minutes should say so more than once). */
export const CAPTURE_FAULT_LOG_INTERVAL_MS = 60_000;

export interface RemoteAudioActivitySnapshot {
  available: boolean;
  lastRemoteAudioAt?: number;
  /** The first remote frame with energy this bot ever captured: when audio first flowed. Kept across
   *  capture restarts and failures, as it is a fact about the run. */
  firstRemoteAudioAt?: number;
  /** Last DELIVERED remote frame, whatever its energy — the capture chain's liveness, as opposed to
   *  `lastRemoteAudioAt` which is presence. A zero-energy frame moves this and not that. */
  lastRemoteFrameAt?: number;
  /** Last time the transport reported a remote source starting to sound (mixed lanes only). Presence, but
   *  not captured audio: it holds the bot in the room and says nothing about the capture chain. */
  lastRemoteSourceAt?: number;
  /** Independent, short-lived proof of an advancing silent receiver. */
  quietReceiverAt?: number;
  /** Delivered remote frames since capture became ready (0 with a live stream => deaf, not silent). */
  framesDelivered?: number;
  /** Remote streams the page reported as CURRENTLY connected and carrying data. `undefined` means
   *  the lane never reports presence (gmeet captures per channel and has no mix): unknown, not zero. */
  streamsConnected?: number;
  /** When the last presence report of ANY count arrived (staleness check). */
  streamsObservedAt?: number;
  /** When the last presence report of a POSITIVE count arrived. Separate from the above because a
   *  remote track legitimately flaps `muted` between talk spurts (DTX): a bot must not conclude the
   *  room emptied because it sampled the gap. */
  streamsPresentAt?: number;
  /** When the last roster scan arrived. `undefined` means the lane has no roster: unknown, not empty. */
  rosterObservedAt?: number;
  /** Since when every scan has shown nobody but the bot; `undefined` while anybody else may be there. */
  rosterEmptySince?: number;
}

/** One page-side head count. `participants` leaves out surfaces recognised as the bot's own and counts
 *  every surface that resolved no name; `selfSeen` says whether the bot's own was recognised. */
export interface RosterScan {
  participants: number;
  named: number;
  selfSeen: boolean;
}

/** Does this scan show nobody but the bot?
 *
 *  An emptied Teams room renders ONE surface, and it may carry no name the self filter can match: the
 *  scan then reads participants=1, named=0. That lone unnamed surface is the bot, unless the bot was
 *  recognised separately — then it is somebody else. No surface at all is a page we cannot read. */
export function isBotOnlyRoster(scan: RosterScan): boolean {
  if (scan.named > 0) return false;
  return scan.participants === (scan.selfSeen ? 0 : 1);
}

export interface RemoteAudioActivitySource {
  snapshot(): RemoteAudioActivitySnapshot;
}

export interface RemoteAudioActivityTap extends RemoteAudioActivitySource {
  /** Capture is attached and can distinguish silence from a missing signal. */
  ready(): void;
  /** Record one REMOTE frame's RMS energy. Local bot speech never enters this seam. */
  observeRemoteEnergy(energy: number): void;
  /** The transport reported a remote contributing source starting to sound. Teams can keep naming the
   *  people it mixes while the captured PCM reads digital silence. Optional, as below. */
  observeRemoteSource?(): void;
  /** Capture stopped or failed; aloneness must fail closed until it is ready again. */
  unavailable(): void;
  /** Page-side report: how many remote streams are connected to the mix RIGHT NOW and carrying
   *  data (#1192). OPTIONAL by design, on both sides: the gmeet lane never calls it (presence stays
   *  unknown), and a tap that does not implement it — a test double, an embedder's own — keeps
   *  compiling and keeps today's behaviour. */
  observeStreamPresence?(count: number, quiet?: boolean): void;
  /** Page-side report: the head count of one roster scan. Optional for the same reasons. */
  observeRosterScan?(scan: RosterScan): void;
}

/** `capture-fault` = "these streams are connected and we are hearing NOTHING from them" — the bot is
 *  deaf, not alone. It is not an immediate leave verdict and not a veto of one: it holds `left_alone`
 *  for one repair attempt and one further window, says so loudly, and then leaves with the fault
 *  recorded (#1192). */
export type AlonenessVerdict = 'alone' | 'not-alone' | 'unavailable' | 'capture-fault';

/** One deployment-selectable rule. Future presence checks can veto by returning not-alone. */
export interface AlonenessAdapter {
  readonly name: string;
  evaluate(snapshot: RemoteAudioActivitySnapshot, now: number, windowMs: number): AlonenessVerdict;
}

export interface TimerScheduler {
  setInterval(callback: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
}

export function createRemoteAudioActivityTap(options: {
  now?: () => number;
  energyFloor?: number;
  rosterStalenessMs?: number;
} = {}): RemoteAudioActivityTap {
  const now = options.now ?? Date.now;
  const rosterStalenessMs = options.rosterStalenessMs ?? DEFAULT_ROSTER_STALENESS_MS;
  /** The roster has named a participant in this run, so its going empty is a change we can believe. A
   *  page whose names never resolved looks the same with people in the room. */
  let rosterHasNamed = false;
  const energyFloor = options.energyFloor ?? REMOTE_AUDIO_ENERGY_FLOOR;
  let state: RemoteAudioActivitySnapshot = { available: false };

  return {
    ready(): void {
      // Frame bookkeeping restarts with capture; the page's stream reports do NOT — they are a fact
      // about the ROOM, not about our capture chain, and survive a capture restart.
      state = { ...state, available: true, lastRemoteAudioAt: now(), lastRemoteFrameAt: undefined, quietReceiverAt: undefined, framesDelivered: 0 };
    },
    observeRemoteEnergy(energy: number): void {
      if (!state.available || !Number.isFinite(energy)) return;
      // ARRIVAL is capture liveness — recorded for every delivered frame, including a digitally
      // silent one. That is the whole deaf/silent distinction (#1192): a capture chain that has
      // broken delivers nothing at all, while a quiet room still delivers frames.
      state = { ...state, lastRemoteFrameAt: now(), framesDelivered: (state.framesDelivered ?? 0) + 1 };
      // Digital silence (or a nonsense reading) is not presence; every other delivered frame is.
      if (energy <= 0 || energy < energyFloor) return;
      const at = now();
      state = { ...state, lastRemoteAudioAt: at, firstRemoteAudioAt: state.firstRemoteAudioAt ?? at };
    },
    observeRemoteSource(): void {
      state = { ...state, lastRemoteSourceAt: now() };
    },
    unavailable(): void {
      // What the PAGE said about the room is not invalidated by our capture dying, so the presence
      // fields survive (they age out on their own staleness). Everything capture owns is dropped —
      // `available: false` is the fail-closed state, and it short-circuits every adapter.
      state = {
        available: false,
        firstRemoteAudioAt: state.firstRemoteAudioAt,
        lastRemoteSourceAt: state.lastRemoteSourceAt,
        streamsConnected: state.streamsConnected,
        streamsObservedAt: state.streamsObservedAt,
        streamsPresentAt: state.streamsPresentAt,
        rosterObservedAt: state.rosterObservedAt,
        rosterEmptySince: state.rosterEmptySince,
      };
    },
    observeStreamPresence(count: number, quiet = false): void {
      if (!Number.isFinite(count) || count < 0) return;
      const at = now();
      state = {
        ...state,
        quietReceiverAt: state.available && count === 1 ? (quiet ? at : state.quietReceiverAt) : undefined,
        streamsConnected: count,
        streamsObservedAt: at,
        streamsPresentAt: count > 0 ? at : state.streamsPresentAt,
      };
    },
    observeRosterScan(scan: RosterScan): void {
      if (!Number.isFinite(scan?.participants) || !Number.isFinite(scan?.named)) return;
      const at = now();
      if (scan.named > 0) rosterHasNamed = true;
      const empty = rosterHasNamed && isBotOnlyRoster(scan);
      // Emptiness is only continuous across scans that actually arrived.
      const continuous = state.rosterObservedAt !== undefined && at - state.rosterObservedAt <= rosterStalenessMs;
      state = {
        ...state,
        rosterObservedAt: at,
        rosterEmptySince: !empty ? undefined : (continuous ? state.rosterEmptySince ?? at : at),
      };
    },
    snapshot(): RemoteAudioActivitySnapshot {
      return { ...state };
    },
  };
}

export const silenceAlonenessAdapter: AlonenessAdapter = {
  name: 'silence',
  evaluate(snapshot, now, windowMs): AlonenessVerdict {
    if (!snapshot.available || snapshot.lastRemoteAudioAt === undefined) return 'unavailable';
    return now - snapshot.lastRemoteAudioAt >= windowMs ? 'alone' : 'not-alone';
  },
};

/** Somebody the transport heard within the window is in the room, whatever the captured PCM read. */
export const speakingSourceAdapter: AlonenessAdapter = {
  name: 'speaking-source',
  evaluate(snapshot, now, windowMs): AlonenessVerdict {
    return snapshot.lastRemoteSourceAt !== undefined && now - snapshot.lastRemoteSourceAt < windowMs ? 'not-alone' : 'alone';
  },
};

/** How long the roster has shown nobody but the bot, or `undefined` when it cannot say so now. */
export function rosterEmptyForMs(
  snapshot: RemoteAudioActivitySnapshot,
  now: number,
  stalenessMs: number = DEFAULT_ROSTER_STALENESS_MS,
): number | undefined {
  if (snapshot.rosterObservedAt === undefined || now - snapshot.rosterObservedAt > stalenessMs) return undefined;
  return snapshot.rosterEmptySince === undefined ? undefined : now - snapshot.rosterEmptySince;
}

/**
 * The deaf-leave guard (#1192): connected streams delivering NOTHING are a broken capture chain,
 * never an empty room.
 *
 * ── one predicate for two cases ──────────────────────────────────────────────────────────────────
 * Frame arrival alone cannot tell an empty room (#866) from a capture chain that died (#1192): both
 * look like "no frames". Capture reports ready as soon as it is attached, before any stream exists,
 * so an empty room reaches the silence window; what separates the two cases is whether a remote
 * stream is CURRENTLY connected and live:
 *
 *   | capture attached | streams live now | frames arriving | truth                | outcome        |
 *   |------------------|------------------|-----------------|----------------------|----------------|
 *   | no               | —                | —               | not hearing yet      | fail closed    |
 *   | yes              | 0                | none            | empty room (#866)    | -> `left_alone` |
 *   | yes              | >=1              | yes             | someone there        | silence window |
 *   | yes              | >=1              | none for a window| deaf bot (#1192)    | hold, repair,  |
 *   |                  |                  |                 |                      | then leave     |
 *   | yes              | >=1, roster empty| none for a window| empty room (#1377)  | -> `left_alone` |
 *   | yes              | unknown (gmeet)  | —               | no presence oracle   | silence window |
 *
 * The roster row exists because Teams keeps its server mix connected after the last participant left:
 * the page's silence gate drops every frame of it, so by audio alone the empty room IS a deaf bot.
 *
 * It is a VETO-ONLY adapter and returns `alone` to mean "no objection" — abstaining, not voting to
 * leave. Composed with the silence adapter (the shipped default) that reads correctly; alone in an
 * `adapters` list it would abstain from everything, which is not a configuration worth having.
 *
 * It abstains whenever the presence signal cannot carry the decision:
 *   - the lane never reports presence (gmeet captures per channel — unknown => today's behaviour);
 *   - the last report is staler than `stalenessMs` (a dead page must not hold a bot open);
 *   - no stream has been reported present recently (the room really did empty — row 2);
 *   - frames are still arriving inside the window (capture is alive; silence is the room's, and a
 *     zero-energy frame keeps counting as silence exactly as before);
 *   - a fresh roster has shown nobody but the bot for longer than its own staleness (#1377). An unknown
 *     or stale roster changes nothing.
 */
export function createDeafCaptureGuardAdapter(options: {
  stalenessMs?: number;
  rosterStalenessMs?: number;
} = {}): AlonenessAdapter {
  const rosterStalenessMs = options.rosterStalenessMs ?? DEFAULT_ROSTER_STALENESS_MS;
  const stalenessMs = options.stalenessMs ?? DEFAULT_STREAM_PRESENCE_STALENESS_MS;
  return {
    name: 'deaf-capture-guard',
    evaluate(snapshot, now, windowMs): AlonenessVerdict {
      if (!snapshot.available) return 'alone';                                   // the monitor owns unavailable
      if (snapshot.streamsObservedAt === undefined) return 'alone';              // presence unknown
      if (now - snapshot.streamsObservedAt > stalenessMs) return 'alone';        // presence stale
      if (snapshot.streamsPresentAt === undefined) return 'alone';               // never any stream (row 2)
      if (now - snapshot.streamsPresentAt > stalenessMs) return 'alone';         // streams are gone (row 2)
      // Two receiver polls plus jitter. An earlier quiet period cannot mask a later stall.
      if (snapshot.streamsConnected === 1 && snapshot.quietReceiverAt !== undefined &&
          now >= snapshot.quietReceiverAt && now - snapshot.quietReceiverAt < 5000) return 'alone';
      if (snapshot.lastRemoteFrameAt !== undefined && now - snapshot.lastRemoteFrameAt < windowMs) {
        return 'alone';                                                          // capture is delivering
      }
      const emptyForMs = rosterEmptyForMs(snapshot, now, rosterStalenessMs);
      if (emptyForMs !== undefined && emptyForMs >= rosterStalenessMs) return 'alone';   // nobody left to hear
      return 'capture-fault';
    },
  };
}

export const deafCaptureGuardAdapter: AlonenessAdapter = createDeafCaptureGuardAdapter();

/** A capture-fault that outlived its repair attempt and one further window, ending the meeting. */
export interface CaptureFaultIncident {
  /** How long the capture-fault verdict has held. */
  deafForMs: number;
  /** Remote streams the page last reported as connected. */
  streamsConnected?: number;
  framesDelivered: number;
}

/** The typed fault a capture-fault leave is recorded as, on the same accumulator (and so the same
 *  terminal lifecycle `stt_fault` and `reason`) every other degradation reaches. The completion
 *  reason stays `left_alone`; this is what tells that leave apart from an emptied room. */
export function captureFaultLeaveFault(i: CaptureFaultIncident): { source: 'capture'; kind: 'capture_fault'; detail: string } {
  return {
    source: 'capture', kind: 'capture_fault',
    detail: `no remote frames from ${i.streamsConnected ?? 'unknown'} connected stream(s) for`
      + ` ${Math.round(i.deafForMs / 1000)}s after the capture repair attempt (frames_delivered=${i.framesDelivered})`,
  };
}

export function resolveAloneSilenceWindowMs(
  explicitEveryoneLeftTimeout: number | undefined,
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): number {
  if (typeof explicitEveryoneLeftTimeout === 'number'
    && Number.isFinite(explicitEveryoneLeftTimeout)
    && explicitEveryoneLeftTimeout > 0) {
    return explicitEveryoneLeftTimeout;
  }
  const raw = env.BOT_ALONE_SILENCE_WINDOW_MS;
  if (raw !== undefined && raw.trim() !== '') {
    const value = Number(raw);
    if (Number.isFinite(value) && value > 0) return value;
    warn(`BOT_ALONE_SILENCE_WINDOW_MS=${JSON.stringify(raw)} is invalid; using the 10-minute default`);
  }
  return DEFAULT_ALONE_SILENCE_WINDOW_MS;
}

export function createSilenceAlonenessSource(options: {
  activity: RemoteAudioActivitySource;
  windowMs: number;
  adapters?: readonly AlonenessAdapter[];
  now?: () => number;
  pollMs?: number;
  setInterval?: TimerScheduler['setInterval'];
  clearInterval?: TimerScheduler['clearInterval'];
  log?: (message: string) => void;
  /** Called AT MOST ONCE per subscription, the first time a capture-fault is suspected (#1192):
   *  the one cheap repair attempt (restart the page-side capture). Optional — with no hook the
   *  guard holds for the same window and then leaves. */
  onCaptureFault?: () => void;
  /** Called once, just before the aloneness callback, when a capture-fault ends the meeting: the
   *  fault outlived the repair attempt by a full window. Lets the caller record why the bot left. */
  onCaptureFaultLeave?: (incident: CaptureFaultIncident) => void;
}): AlonenessSource {
  const now = options.now ?? Date.now;
  const pollMs = options.pollMs ?? DEFAULT_ALONENESS_POLL_MS;
  const adapters = options.adapters ?? [silenceAlonenessAdapter, deafCaptureGuardAdapter, speakingSourceAdapter];
  const setIntervalFn = options.setInterval ?? ((callback, ms) => setInterval(callback, ms));
  const clearIntervalFn = options.clearInterval ?? ((handle) => clearInterval(handle as ReturnType<typeof setInterval>));
  const log = options.log ?? ((message) => console.log(`[bot] ${message}`));

  return {
    onAlone(callback): () => void {
      let handle: unknown;
      let stopped = false;
      let fired = false;
      /** Capture-fault incident state (#1192): when it started, when it last said so, and whether
       *  the single repair attempt has been spent. */
      let captureFaultSince: number | null = null;
      let captureFaultLoggedAt: number | null = null;
      let captureFaultRepairAttempted = false;

      const stop = (): void => {
        if (stopped) return;
        stopped = true;
        if (handle !== undefined) clearIntervalFn(handle);
      };
      const tick = (): void => {
        if (stopped || fired || adapters.length === 0) return;
        const at = now();
        const snapshot = options.activity.snapshot();
        let captureFault = false;
        let held = false;
        for (const adapter of adapters) {
          const verdict = adapter.evaluate(snapshot, at, options.windowMs);
          // A deaf capture is not an immediate leave and not a veto: it withholds the verdict for
          // a bounded time and reports.
          if (verdict === 'capture-fault') { captureFault = true; continue; }
          if (verdict !== 'alone') { held = true; break; }
        }
        // The incident ends only when the capture delivers a frame again. A capture restart
        // re-latches ready, which makes the silence adapter object for one window without any
        // frame arriving; that objection holds the leave but does not restart the incident clock.
        const delivered = captureFaultSince !== null
          && snapshot.lastRemoteFrameAt !== undefined && snapshot.lastRemoteFrameAt >= captureFaultSince;
        if (delivered || (!held && !captureFault)) {
          captureFaultSince = null;
          captureFaultLoggedAt = null;
        }
        // A room still held by a speaking source can have a dead capture: that is reported and repaired
        // like any other, only the leave waits until the sources stop too.
        if (held && !captureFault) return;
        if (captureFault) {
          // Streams are connected and delivering nothing — the bot is deaf, not alone (#1192).
          // Hold the meeting open, attempt one capture restart, and keep checking. A fault that
          // persists one full window after that attempt ends the meeting: a capture that is still
          // silent by then is not coming back, and holding longer only runs the bot to the
          // orchestrator's maxActiveMs ceiling with nothing captured.
          if (captureFaultSince === null) captureFaultSince = at;
          const deafForMs = at - captureFaultSince;
          if (!held && deafForMs >= options.windowMs) {
            captureFaultSince = null;
            captureFaultLoggedAt = null;
            fired = true;
            stop();
            log(`aloneness: capture-fault persisted after the repair attempt — leaving`
              + ` (streams=${snapshot.streamsConnected}, frames_delivered=${snapshot.framesDelivered ?? 0},`
              + ` last_frame_at=${snapshot.lastRemoteFrameAt ?? 'never'}, window_ms=${options.windowMs},`
              + ` deaf_for_ms=${deafForMs})`);
            try {
              options.onCaptureFaultLeave?.({
                deafForMs,
                streamsConnected: snapshot.streamsConnected,
                framesDelivered: snapshot.framesDelivered ?? 0,
              });
            } catch { /* recording the reason must never block the leave */ }
            callback();
            return;
          }
          if (captureFaultLoggedAt === null || at - captureFaultLoggedAt >= CAPTURE_FAULT_LOG_INTERVAL_MS) {
            captureFaultLoggedAt = at;
            log(`aloneness: capture-fault suspected (streams=${snapshot.streamsConnected}, no frames for window)`
              + ` — holding left_alone (frames_delivered=${snapshot.framesDelivered ?? 0},`
              + ` last_frame_at=${snapshot.lastRemoteFrameAt ?? 'never'}, window_ms=${options.windowMs},`
              + ` deaf_for_ms=${deafForMs})`);
          }
          if (!captureFaultRepairAttempted && options.onCaptureFault) {
            captureFaultRepairAttempted = true;
            log('aloneness: capture-fault — attempting one capture restart');
            try { options.onCaptureFault(); } catch { /* a repair attempt must never break the monitor */ }
          }
          return;
        }
        fired = true;
        stop();
        log(`aloneness: silence verdict (last_remote_audio_at=${snapshot.lastRemoteAudioAt}, window_ms=${options.windowMs},`
          + ` roster_empty_for_ms=${rosterEmptyForMs(snapshot, at) ?? 'unknown'})`);
        callback();
      };

      handle = setIntervalFn(tick, pollMs);
      tick();
      return stop;
    },
  };
}

/** Heard remote audio, accumulated while no STT round-trip settles, before the lane is declared
 *  deaf. Two minutes of audible meeting with no transcription attempt at all is no pause a
 *  transcription lane takes on its own: its tick submits every few seconds of speech. */
export const DEFAULT_DEAF_LANE_AUDIBLE_MS = 2 * 60 * 1000;

export interface DeafLaneIncident {
  /** Remote audio heard since the last settled STT round-trip. */
  audibleMs: number;
  /** Wall time since the last settled STT round-trip (or since capture became ready). */
  sinceSttMs: number;
  framesDelivered: number;
}

/** The typed STT fault a deaf lane is recorded as — the same accumulator, and so the same terminal
 *  lifecycle `stt_fault`, every refused STT call reaches. `lane` is the lane's own account of what it
 *  did with the audio (its coverage line), so a quiet microphone, room noise and a lane that skips
 *  speech are told apart after the meeting. */
export function deafLaneFault(i: DeafLaneIncident, lane?: string): { source: 'stt'; kind: 'lane_deaf'; detail: string } {
  return {
    source: 'stt', kind: 'lane_deaf',
    detail: `${Math.round(i.audibleMs / 1000)}s of remote audio heard with no STT round-trip for ${Math.round(i.sinceSttMs / 1000)}s${lane ? `; ${lane}` : ''}`,
  };
}

export interface DeafLaneMonitor {
  /** One STT round-trip settled (result or typed fault) — the lane is attempting transcription. */
  noteTranscribe(): void;
  /** `transcribe` with every settled round-trip noted. The call and every property the lane reads
   *  off the closure (the STT client's back-pressure gate) pass through unchanged. */
  watch<T extends (...args: never[]) => Promise<unknown>>(transcribe: T): T;
  /** Start polling; returns the stop function. */
  start(): () => void;
}

/**
 * The deaf-LANE guard — the sibling of the deaf-capture guard one hop further down the chain.
 * Capture-fault is "streams are connected and no frames arrive"; this is "frames with energy keep
 * arriving and the transcription lane never asks STT about them". The second shape is otherwise
 * invisible: CPU stays busy, the segmenter keeps running, the meeting reads `active`, no error is
 * raised anywhere, and the transcript simply stops.
 *
 * It counts HEARD time (poll intervals in which a delivered frame carried energy) since the last
 * STT round-trip settled, so a quiet room never accumulates toward it and sparse noise accumulates
 * slowly. Crossing `audibleMs` is one incident: stated loudly, re-stated every
 * CAPTURE_FAULT_LOG_INTERVAL_MS while it persists, and handed to `onDeaf` once (the typed report
 * the terminal lifecycle event carries). The next settled round-trip ends the incident.
 */
export function createDeafLaneMonitor(options: {
  activity: RemoteAudioActivitySource;
  audibleMs?: number;
  now?: () => number;
  pollMs?: number;
  setInterval?: TimerScheduler['setInterval'];
  clearInterval?: TimerScheduler['clearInterval'];
  log?: (message: string) => void;
  onDeaf?: (incident: DeafLaneIncident) => void;
}): DeafLaneMonitor {
  const now = options.now ?? Date.now;
  const pollMs = options.pollMs ?? DEFAULT_ALONENESS_POLL_MS;
  const threshold = options.audibleMs ?? DEFAULT_DEAF_LANE_AUDIBLE_MS;
  const setIntervalFn = options.setInterval ?? ((callback, ms) => setInterval(callback, ms));
  const clearIntervalFn = options.clearInterval ?? ((handle) => clearInterval(handle as ReturnType<typeof setInterval>));
  const log = options.log ?? ((message) => console.error(`[bot] ${message}`));

  let lastSttAt: number | null = null;
  let audibleMs = 0;
  let lastHeardAt: number | undefined;
  let lastTickAt: number | null = null;
  let deafSince: number | null = null;
  let deafLoggedAt: number | null = null;

  const tick = (): void => {
    const at = now();
    const snapshot = options.activity.snapshot();
    const elapsed = lastTickAt === null ? 0 : at - lastTickAt;
    lastTickAt = at;
    if (!snapshot.available) { audibleMs = 0; lastHeardAt = undefined; return; }
    if (lastSttAt === null) lastSttAt = at;     // the clock starts when capture can hear
    const heard = snapshot.lastRemoteAudioAt;
    if (heard !== undefined && heard !== lastHeardAt) {
      if (lastHeardAt !== undefined) audibleMs += elapsed;
      lastHeardAt = heard;
    }
    if (audibleMs < threshold) return;
    const incident: DeafLaneIncident = { audibleMs, sinceSttMs: at - lastSttAt, framesDelivered: snapshot.framesDelivered ?? 0 };
    if (deafSince === null) {
      deafSince = at;
      try { options.onDeaf?.(incident); } catch { /* a report must never break the monitor */ }
    }
    if (deafLoggedAt === null || at - deafLoggedAt >= CAPTURE_FAULT_LOG_INTERVAL_MS) {
      deafLoggedAt = at;
      log(`DEAF LANE: ${Math.round(incident.audibleMs / 1000)}s of remote audio heard and no STT round-trip for`
        + ` ${Math.round(incident.sinceSttMs / 1000)}s (frames_delivered=${incident.framesDelivered},`
        + ` deaf_for_ms=${at - deafSince}) — audio is arriving and is not being transcribed`);
    }
  };

  const noteTranscribe = (): void => {
    lastSttAt = now();
    audibleMs = 0;
    if (deafSince !== null) log(`DEAF LANE cleared: STT round-trip after ${now() - deafSince}ms deaf`);
    deafSince = null;
    deafLoggedAt = null;
  };

  return {
    noteTranscribe,
    watch<T extends (...args: never[]) => Promise<unknown>>(transcribe: T): T {
      const watched = (...args: Parameters<T>) => transcribe(...args).finally(noteTranscribe);
      return Object.assign(watched, transcribe) as unknown as T;
    },
    start(): () => void {
      const handle = setIntervalFn(tick, pollMs);
      (handle as { unref?: () => void })?.unref?.();
      let stopped = false;
      return () => { if (!stopped) { stopped = true; clearIntervalFn(handle); } };
    },
  };
}
