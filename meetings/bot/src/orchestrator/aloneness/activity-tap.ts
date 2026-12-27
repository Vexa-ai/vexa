/**
 * The record of what the bot hears from the others: when a remote frame last arrived, when one last carried sound,
 * how many remote streams the page says are connected, and whether the page shows anyone but the bot.
 *
 * Capture writes to it; the monitors only read snapshots. The bot's own speech never enters it.
 */
import { DEFAULT_ROSTER_STALENESS_MS, isBotOnlyRoster, type RosterScan } from './roster.js';

/** Presence floor for a DELIVERED remote frame — deliberately 0 (arrival is the signal).
 *
 *  Capture is the single silence oracle: the page emits a frame only when its PEAK sample exceeds
 *  its own gate (`audio.ts` / `audio.ts`, 0.005), and the activity tap sits on the
 *  Node side of that gate (`capture/frame-taps.ts`). So every frame that reaches this seam has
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

/** A pause in the page's speaking marks longer than this ends a stretch of speech. */
export const SPEAKING_PAUSE_MS = 15_000;

export interface RemoteAudioActivitySnapshot {
  available: boolean;
  /** When capture first became ready. Kept across capture restarts and failures. */
  firstReadyAt?: number;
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
  /** Remote audio tracks the page holds, muted ones included; `undefined` where the page does not say. */
  tracksHeld?: number;
  /** When the page first held a remote audio track, muted or not. */
  firstTrackAt?: number;
  /** Since when every scan has named somebody other than the bot; `undefined` while none is shown. */
  othersSince?: number;
  /** The most people other than the bot that one scan counted. */
  mostOthers?: number;
  /** When the page last marked somebody other than the bot as speaking, and since when it has done so without a pause
   *  over SPEAKING_PAUSE_MS. A mark on the page, not sound. */
  othersSpokeAt?: number;
  othersSpeakingSince?: number;
  /** The page has had a place to show the others speaking, so that no mark means nobody spoke. */
  speakingReadable?: boolean;
  /** When the last roster scan arrived. `undefined` means the lane has no roster: unknown, not empty. */
  rosterObservedAt?: number;
  /** Since when every scan has shown nobody but the bot; `undefined` while anybody else may be there. */
  rosterEmptySince?: number;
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
  observeStreamPresence?(count: number, quiet?: boolean, held?: number): void;
  /** Page-side report: the head count of one roster scan. Optional for the same reasons. */
  observeRosterScan?(scan: RosterScan): void;
  /** Page-side report: somebody other than the bot is marked as speaking now. Optional for the same reasons. */
  observeOtherSpeaking?(): void;
  /** Page-side report: a mark that somebody other than the bot speaks, on any platform. For the log's count only; the
   *  record itself takes nothing from it. */
  observeSpeakingMark?(): void;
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
      const at = now();
      state = { ...state, available: true, firstReadyAt: state.firstReadyAt ?? at, lastRemoteAudioAt: at, lastRemoteFrameAt: undefined, quietReceiverAt: undefined, framesDelivered: 0 };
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
        firstReadyAt: state.firstReadyAt,
        firstRemoteAudioAt: state.firstRemoteAudioAt,
        lastRemoteSourceAt: state.lastRemoteSourceAt,
        streamsConnected: state.streamsConnected,
        streamsObservedAt: state.streamsObservedAt,
        streamsPresentAt: state.streamsPresentAt,
        rosterObservedAt: state.rosterObservedAt,
        rosterEmptySince: state.rosterEmptySince,
        tracksHeld: state.tracksHeld,
        firstTrackAt: state.firstTrackAt,
        othersSince: state.othersSince,
        mostOthers: state.mostOthers,
        othersSpokeAt: state.othersSpokeAt,
        othersSpeakingSince: state.othersSpeakingSince,
        speakingReadable: state.speakingReadable,
      };
    },
    observeStreamPresence(count: number, quiet = false, held?: number): void {
      if (!Number.isFinite(count) || count < 0) return;
      const at = now();
      state = {
        ...state,
        quietReceiverAt: state.available && count === 1 ? (quiet ? at : state.quietReceiverAt) : undefined,
        streamsConnected: count,
        streamsObservedAt: at,
        streamsPresentAt: count > 0 ? at : state.streamsPresentAt,
        tracksHeld: held,
        firstTrackAt: state.firstTrackAt ?? (count > 0 || (held ?? 0) > 0 ? at : undefined),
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
        othersSince: scan.named > 0 ? (continuous ? state.othersSince ?? at : at) : undefined,
        mostOthers: Math.max(state.mostOthers ?? 0, scan.participants),
        speakingReadable: state.speakingReadable || (scan.observable ?? 0) > 0 || undefined,
        rosterEmptySince: !empty ? undefined : (continuous ? state.rosterEmptySince ?? at : at),
      };
    },
    observeOtherSpeaking(): void {
      const at = now();
      const goesOn = state.othersSpokeAt !== undefined && at - state.othersSpokeAt <= SPEAKING_PAUSE_MS;
      state = { ...state, othersSpokeAt: at, othersSpeakingSince: goesOn ? state.othersSpeakingSince : at, speakingReadable: true };
    },
    snapshot(): RemoteAudioActivitySnapshot {
      return { ...state };
    },
  };
}
