/**
 * Capture bridge (2b) — the browser-resident capture → pipeline pump + the speak and chat-send paths.
 *
 * ╔══════════════════════════════════════════════════════════════════════════════════════╗
 * ║ L4 (VM): live-validated against a real meeting.                                         ║
 * ║ This whole file is BROWSER-RESIDENT glue: it injects page-side capture, bridges PCM     ║
 * ║ frames over the Playwright boundary, and drives the meeting-UI mic for speaking. None   ║
 * ║ of it can be proven by a unit test (no DOM, no MediaRecorder, no PulseAudio in CI) — it ║
 * ║ is code-complete + build-clean, and PROVEN only by the VM run. The offline-provable     ║
 * ║ engine it pumps into is pipeline.ts (L2/L3).                                            ║
 * ╚══════════════════════════════════════════════════════════════════════════════════════╝
 *
 * Ported faithfully from the working production bot
 *   services/vexa-bot/core/src/index.ts:
 *     • launch (authenticated, persistent context + S3 restore)  → index.ts:2313–2347
 *     • the per-speaker bridge binding + page-side capture wiring → index.ts:1930, 1947–1957
 *     • the Node-side frame callback shape (speakerIndex, number[]) → index.ts:1598–1605
 *     • the speak path (Redis act → meeting-UI mic unmute → PulseAudio tts_sink) → index.ts:595, 1039–1059
 *
 * Isolation note: the page-side capture module (@vexa/gmeet-capture / @vexa/capture-codec) is
 * NOT a bot dependency (gate:isolation) — it is a BROWSER bundle loaded into the page at runtime
 * (production's `window.VexaBrowserUtils`, installed via addInitScript of the prebuilt
 * browser-utils.global.js). The Node side here imports nothing from those packages; PCM frames
 * cross as plain `(speakerIndex: number, samples: number[])` over `page.exposeFunction`, exactly
 * as production does, so the bot's import surface stays within the gate.
 */
import {
  launchPersistentBrowser,
  syncBrowserDataFromS3,
  cleanStaleLocks,
  getAuthenticatedBrowserArgs,
  makeEphemeralProfileDir,
  removeProfileDir,
  restrictNavigation,
  withStoredSession,
  authenticatedNavigationDomains,
  withSiteIsolation,
  type AuthPlatform,
  type Page,
  type BrowserContext,
} from '@vexa/remote-browser';
import { getJoinBrowserArgs, getDisplayFillBrowserArgs, telemostCallFrame, describeZoomSignInCookies, micButtonSelectors, talkTileSelector, talkTileNameSelector, askFrame, framesOf, resolveConferenceFrame } from '@vexa/join';
import type { RecordingMasterFormat } from '@vexa/recording';
import { isMixedLanePlatform, isPerTrackLanePlatform, type Invocation } from '../config/index.js';
import type { BotPipeline } from '../transcription/bot-pipeline.js';
import { recordingTimesliceMs, type BotRecordingSink, type ChunkInfo } from '../recording/chunk-sink.js';
import type { ParticipantObserver } from '../orchestrator/retained-context.js';
import { wantsVideoCapture } from '../recording/video-recording.js';
import type { TelemetrySink } from '../orchestrator/ports.js';
import type { RemoteAudioActivityTap, RosterScan } from '../orchestrator/aloneness/monitor.js';
import { createTtsPlayback } from '../recording/tts-playback.js';
import { createSpeakQueue, micStateFromControl, type MicPort, type MicState, type SpeakController } from '../recording/speak-controller.js';
import { writeBackSession, shouldWriteBack, type SignInEvidence } from '../session/writeback.js';
import { restoreSession } from '../session/restore.js';
import { BROWSER_UTILS_PATH, type CaptureScript } from './capture-loader.js';
import { meetingNavigationPolicy, pinMeetingHostArgs } from '../join/navigation.js';
import { guardMeetingNavigation, type NavigationGuard } from '../join/navigation-guard.js';

/** Float32 PCM → base64 of its little-endian bytes — the EXACT codec wire payload, so a stored
 *  captured-signal.v1 frame round-trips through @vexa/capture-codec (encode→decode→same PCM). */
export function pcmToBase64(pcm: Float32Array): string {
  return Buffer.from(pcm.buffer, pcm.byteOffset, pcm.byteLength).toString('base64');
}
/** Cheap level read for a captured frame (and the no-signal/silence oracle later). */
export function rmsOf(pcm: Float32Array): number {
  if (!pcm.length) return 0;
  let s = 0;
  for (let i = 0; i < pcm.length; i++) s += pcm[i] * pcm[i];
  return Math.sqrt(s / pcm.length);
}

/** The activity observer sits only on REMOTE browser capture callbacks. The local speak/TTS
 * path never calls it, so bot speech cannot extend the meeting's silence window. */
export function makeRemoteAudioEnergyTap(activity?: RemoteAudioActivityTap) {
  return (pcm: Float32Array): void => activity?.observeRemoteEnergy(rmsOf(pcm));
}

/**
 * Build the O-TEL-1 raw-signal tap — the EXACT closure the capture bridge tees each frame into,
 * factored out so it is offline-provable WITHOUT a Playwright page (telemetry.test.ts drives this
 * directly). When `telemetry` is unset the returned tap is a single truthiness check — zero
 * overhead, the proven capture path is byte-for-byte unchanged. captureFrame is fire-and-forget;
 * a tap throw is swallowed so it can NEVER reach the pipeline.
 */
export function makeTelemetryTap(lane: 'gmeet' | 'mixed', telemetry?: TelemetrySink) {
  let seq = 0;
  return (speakerIndex: number, pcm: Float32Array, ts: number, speakerName?: string, hint?: string): void => {
    if (!telemetry) return;   // unset ⇒ one branch, nothing computed (never alter the capture path)
    try {
      telemetry.captureFrame({ seq: seq++, ts, speakerIndex, speakerName, hint, pcm: pcmToBase64(pcm), pcm_len: pcm.length, rms: rmsOf(pcm), lane });
    } catch { /* telemetry must not break capture */ }
  };
}

/**
 * Build the mixed-lane speaker-hint sink — the EXACT closure the bridge exposes as
 * `__vexaSpeakerHint`, factored out so it is offline-provable WITHOUT a Playwright page.
 *
 * CLOCK CONTRACT: hint tMs and audio tsMs entering the pipeline share ONE domain —
 * epoch ms. The page-side watchers stamp Date.now() (epoch), so normally the value
 * passes through untouched; a page that emits a non-epoch time (e.g. a relative
 * performance.now()) would make every hint window miss every speech turn, so an
 * implausible skew is re-stamped Node-side and warned LOUDLY, never silently bound
 * to nothing. Also counts arrivals (C1 hop 2: page → Node).
 */
export const HINT_MAX_SKEW_MS = 10 * 60 * 1000;
export function makeSpeakerHintSink(
  pipeline: Pick<BotPipeline, 'recordHint'>,
  warn: (m: string) => void = (m) => console.warn(m),
  /** O-TEL-1: the same sink the audio tap feeds. Mixed-lane hints arrive HERE, not on the audio
   *  frames, so a session recorded without this tee stores audio that can never reproduce
   *  attribution offline. Teed with the post-guard `t`, so the stored hint carries the clock the
   *  pipeline actually saw. */
  telemetry?: TelemetrySink,
  /** Hears every hint after the pipeline has it, with the same post-guard time. */
  retain?: (name: string, tMs: number, isEnd: boolean) => void,
): { sink: (name: string, tMs?: number, isEnd?: boolean) => void; crossed: () => number } {
  let crossed = 0;
  return {
    crossed: () => crossed,
    sink: (name: string, tMs?: number, isEnd?: boolean): void => {
      crossed++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] hint-clock-skew: hint tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (name=${name})`);
        t = Date.now();
      }
      if (telemetry?.captureHint) {
        try { telemetry.captureHint({ type: 'hint', t, name, isEnd, lane: 'mixed' }); }
        catch { /* telemetry must not break capture */ }
      }
      pipeline.recordHint(name, t, isEnd);
      try { retain?.(name, t, isEnd === true); } catch { /* never breaks capture */ }
    },
  };
}

/**
 * One CSRC transition as it crosses the capture bridge — the transport sensor's captured-signal
 * record.
 *
 * The mixed lane's audio is a single server-side mix, so nothing in the waveform says who is
 * speaking; the RTP layer, however, labels that mix with the sources it mixed. A transition is a
 * turn edge OBSERVED rather than inferred: `csrc` is the transport's own per-stream-stable id for
 * a source (a number, not a name — this record names nobody) and `active` is the edge's direction.
 *
 * Like `TeamsCaptionRecord` it is deliberately NOT a `HintEvent`: a hint feeds the name binder, and
 * an observation that silently became one would change attribution behaviour under cover of a
 * diagnostic. In this iteration NOTHING reads this record. `t` shares the audio frames' epoch-ms
 * clock — the only reason a stored tape can line these edges up against the audio at all.
 */
export interface CsrcRecord {
  type: 'csrc';
  t: number;
  /** The RTP contributing-source identifier (an unsigned 32-bit number, stable per stream). */
  csrc: number;
  active: boolean;
  /** 0..1 where the UA supplies it. Carried for offline analysis; never interpreted here. */
  audioLevel?: number;
  /** The media clock of the contribution, for offline alignment against the audio. */
  rtpTimestamp?: number;
  lane: 'mixed';
}

/** A telemetry sink that can ALSO store CSRC transitions. Structural + OPTIONAL for the same
 *  reason as the caption sink below: a recorder without the method degrades to log-only rather
 *  than to a throw inside the capture path. */
export type CsrcCapableSink = TelemetrySink & { captureCsrc?: (rec: CsrcRecord) => void };

/**
 * One typed observation from the capture path, as it crosses the bridge.
 *
 * Every producer here already emits typed observations — `signal-absent`, `indicator-silent`,
 * `captions-absent`, `main-audio-absent`, `csrc-poll-error` — and until now every one of them was
 * ONLY a log line, in a pod that is deleted minutes later. So a stored fixture could reproduce
 * what the bot HEARD but never what it NOTICED, and the question a fixture is usually asked —
 * "was the signal missing, or did we mis-read a signal that was there?" — had no answer inside
 * the fixture at all. They are data now. The log lines are unchanged: this is additive.
 *
 * `observation` is the producer's own payload, carried VERBATIM. The bridge adds only arrival
 * metadata (when, from which producer, in which lane) and interprets nothing — a bridge that
 * normalized these would be deciding, at capture time, what a later analysis is allowed to see.
 */
export interface ObservationRecord {
  type: 'observation';
  /** Epoch ms — the same clock the frames, hints, captions and transitions carry. */
  t: number;
  /** Which producer emitted it: 'teams-speakers' · 'teams-captions' · 'teams-codec' · 'mixed' · 'csrc' · 'bot'. */
  source: string;
  lane: 'gmeet' | 'mixed';
  observation: Record<string, unknown>;
}

/** A telemetry sink that can ALSO store observations. Structural + OPTIONAL, as above. */
export type ObservationCapableSink = TelemetrySink & { captureObservation?: (rec: ObservationRecord) => void };

/**
 * Build the observation sink — the EXACT closure the bridge exposes as `__vexaObservation`,
 * factored out like its siblings so it is offline-provable WITHOUT a Playwright page.
 *
 * A payload that is not an object (a page handing over a string, or nothing at all) is wrapped
 * rather than dropped: a malformed observation still says that something happened, and dropping
 * it would make the sidecar quietly disagree with the log. Clock guard as everywhere else.
 */
export function makeObservationSink(
  lane: 'gmeet' | 'mixed',
  telemetry?: ObservationCapableSink,
  warn: (m: string) => void = (m) => console.warn(m),
  /** The ONE observation the lane consumes rather than merely stores: a roster display name.
   *  Everything else here stays a diagnostic. Called with the re-stamped time, after storage, for
   *  the same reason the transport edges are — a fixture that lacks what the run acted on cannot
   *  reproduce the run. */
  consumeRosterName?: (name: string, tMs: number) => void,
  /** …and the producer's account of how much of the roster it could read. */
  consumeRosterCoverage?: (named: number, participants: number, tMs: number) => void,
): { sink: (source: string, obs: unknown, tMs?: number) => void; crossed: () => number; stored: () => number } {
  let crossed = 0;
  let stored = 0;
  return {
    crossed: () => crossed,
    stored: () => stored,
    sink: (source: string, obs: unknown, tMs?: number): void => {
      crossed++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] observation-clock-skew: tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (source=${source})`);
        t = Date.now();
      }
      const payload: Record<string, unknown> = obs && typeof obs === 'object'
        ? obs as Record<string, unknown>
        : { note: String(obs) };
      if (typeof telemetry?.captureObservation === 'function') {
        try { telemetry.captureObservation({ type: 'observation', t, source, lane, observation: payload }); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // A roster name is WHO IS IN THE ROOM. It is not a hint and carries no time of speech, so it
      // can never attribute a turn on its own — it supplies canonical casing and it is what lets the
      // namer conclude, when one track and one name are all that remain, that they are each other.
      if (payload.type === 'roster-name' && typeof payload.name === 'string' && payload.name) {
        try { consumeRosterName?.(payload.name, t); } catch { /* never breaks capture */ }
      }
      if (payload.type === 'roster-coverage'
        && typeof payload.named === 'number' && typeof payload.participants === 'number') {
        try { consumeRosterCoverage?.(payload.named, payload.participants, t); } catch { /* never breaks capture */ }
      }
    },
  };
}

/**
 * Build the mixed-lane CSRC sink — the EXACT closure the bridge exposes as `__vexaCsrc`, factored
 * out like makeSpeakerHintSink / makeTeamsCaptionSink so it is offline-provable WITHOUT a
 * Playwright page.
 *
 * CLOCK CONTRACT is the hint sink's, for the same reason and with the same treatment: the page
 * resolves each contributing source's timestamp into epoch ms before it crosses, and a page that
 * emitted something else (a raw performance clock, a media clock) would store turn edges against a
 * clock the audio does not share — so an implausible skew is re-stamped Node-side and warned
 * LOUDLY rather than silently bound to nothing.
 *
 * Never throws into the capture path: this is a diagnostic, and a diagnostic that can break a
 * meeting is worse than no diagnostic at all.
 */
export function makeCsrcSink(
  telemetry?: CsrcCapableSink,
  warn: (m: string) => void = (m) => console.warn(m),
  /** The mixed lane's turn spine. Receives the RE-STAMPED record, so the pipeline and the stored
   *  sidecar can never disagree about when an edge happened — which is the whole basis on which a
   *  replay reproduces a live run. Optional: the gmeet lane has no server-side mix to consult. */
  consume?: (ev: { csrc: number; active: boolean; tMs: number; audioLevel?: number }) => void,
  /** Aloneness: a source that starts to sound is a remote person, whatever the captured PCM reads. */
  activity?: RemoteAudioActivityTap,
): {
  sink: (csrc: number, active: boolean, tMs?: number, audioLevel?: number, rtpTimestamp?: number) => void;
  crossed: () => number;
  stored: () => number;
} {
  let crossed = 0;
  let stored = 0;
  return {
    crossed: () => crossed,
    stored: () => stored,
    sink: (csrc: number, active: boolean, tMs?: number, audioLevel?: number, rtpTimestamp?: number): void => {
      crossed++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] csrc-clock-skew: transition tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (csrc=${csrc})`);
        t = Date.now();
      }
      const record: CsrcRecord = {
        type: 'csrc', t, csrc, active, lane: 'mixed',
        ...(typeof audioLevel === 'number' ? { audioLevel } : {}),
        ...(typeof rtpTimestamp === 'number' ? { rtpTimestamp } : {}),
      };
      if (typeof telemetry?.captureCsrc === 'function') {
        try { telemetry.captureCsrc(record); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // The lane consumes the edge AFTER it is stored: an edge the live run acted on but the
      // fixture does not contain is an edge no replay can ever reproduce.
      try { consume?.({ csrc, active, tMs: t, ...(typeof audioLevel === 'number' ? { audioLevel } : {}) }); }
      catch { /* the spine must not break capture either */ }
      // Level 0 is a source the mixer lists and nobody can hear.
      if (active && audioLevel !== 0) activity?.observeRemoteSource?.();
    },
  };
}

/** One Teams live-caption entry as it crosses the capture bridge — the caption lane's
 *  captured-signal record. Teams' OWN ASR attributes each caption to a named participant, so this
 *  is an ALTERNATIVE speaker-attribution SOURCE to the voice-level-outline hints; in THIS
 *  iteration it is observation data only. It is deliberately NOT a `HintEvent`: a hint feeds the
 *  name binder, and a caption that silently became one would change attribution behaviour under
 *  cover of a diagnostic. `t` shares the audio frames' epoch-ms clock. */
export interface TeamsCaptionRecord {
  type: 'caption';
  t: number;
  platform: 'teams';
  name: string;
  text: string;
  /** false ⇒ flushed mid-refinement at teardown (the meeting's tail), not settled. */
  stable: boolean;
  lane: 'mixed';
}

/** A telemetry sink that can ALSO store caption records. Structural and OPTIONAL: the recorder in
 *  telemetry/recorder.ts does not implement `captureCaption` yet (that file is another session's surface
 *  today), so captions currently land on the bot's log only, and the tape write lights up the
 *  moment the recorder grows the method — with no change here. Duck-typed through a named type
 *  rather than an inline cast, so the shape the recorder must implement is written down. */
export type CaptionCapableSink = TelemetrySink & { captureCaption?: (caption: TeamsCaptionRecord) => void };

/**
 * Build the Teams caption sink — the EXACT closure the bridge exposes as `__vexaTeamsCaption`,
 * factored out like makeSpeakerHintSink / makeTelemetryTap so it is offline-provable WITHOUT a
 * Playwright page.
 *
 * CLOCK CONTRACT is the hint sink's, for the same reason: the page stamps Date.now() (epoch), and
 * a page emitting a non-epoch time would store captions against a clock nothing else shares — so
 * an implausible skew is re-stamped Node-side and warned LOUDLY rather than silently kept.
 *
 * Never throws into the capture path: a caption is a diagnostic, and a diagnostic that can break a
 * meeting is worse than no diagnostic at all.
 */
export function makeTeamsCaptionSink(
  telemetry?: CaptionCapableSink,
  log: (m: string) => void = (m) => console.log(m),
  warn: (m: string) => void = (m) => console.warn(m),
  /** The caption AUTHOR, as name evidence for a transport track. Only the name and the time cross:
   *  the caption TEXT is Teams' ASR and never becomes our transcript. */
  consumeName?: (name: string, tMs: number) => void,
): { sink: (name: string, text: string, tMs?: number, stable?: boolean) => void; count: () => number; stored: () => number } {
  let count = 0;
  let stored = 0;
  return {
    count: () => count,
    stored: () => stored,
    sink: (name: string, text: string, tMs?: number, stable?: boolean): void => {
      count++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] caption-clock-skew: caption tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (name=${name})`);
        t = Date.now();
      }
      const record: TeamsCaptionRecord = { type: 'caption', t, platform: 'teams', name, text, stable: stable !== false, lane: 'mixed' };
      if (typeof telemetry?.captureCaption === 'function') {
        try { telemetry.captureCaption(record); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // Only a SETTLED caption is evidence: a mid-refinement entry can still change its author.
      if (record.stable && name) { try { consumeName?.(name, t); } catch { /* never break capture */ } }
      log(`[bot] teams-caption ${record.stable ? 'stable' : 'partial'} ${name}: ${text.slice(0, 80)}`);
    },
  };
}

/**
 * Captions are OFF by default (since 2026-08-11), reversing the earlier default.
 *
 * Enabling them meant the bot clicking through the meeting's own UI — changing what the humans in
 * the room see — to obtain a name source. That trade is no longer worth making, because it was
 * measured and the source turned out to be redundant: replaying the m30, m34 and m36 tapes with
 * caption evidence WITHHELD produced byte-identical naming on all three (m34's per-track evidence
 * 7132/10372/82831 ms either way, m36's 46923 ms either way). Every track that captions helped name
 * was already named by the DOM and the roster. The lane paid a visible intrusion for nothing.
 *
 * The code path is kept and unchanged, behind this flag: set VEXA_TEAMS_ENABLE_CAPTIONS=1 to switch
 * it back on. It is a second, independent attribution source and is worth having available — for a
 * tenant whose outline never renders, or the next time a fixture argues for it. What it may no
 * longer do is switch itself on in somebody's meeting by default.
 *
 * A meeting where captions are already on is unaffected: this governs whether the BOT enables them,
 * not whether the reader consumes what it finds.
 */
const TEAMS_ENABLE_CAPTIONS = process.env.VEXA_TEAMS_ENABLE_CAPTIONS === '1';
/** How many times to try the menu path before giving up (each attempt is ~3 s of UI waits). */
const TEAMS_ENABLE_CAPTIONS_ATTEMPTS = Math.max(1, Number(process.env.VEXA_TEAMS_ENABLE_CAPTIONS_ATTEMPTS || 3));

/** Usable range of the window below. The floor is the sensor's poll cadence (`CSRC_POLL_MS`, not
 *  imported: this file must not pull the page-side bundle into the Node build). */
const CSRC_MIN_INACTIVE_MS = 100;
const CSRC_MAX_INACTIVE_MS = 10_000;
/**
 * How long the Teams transport sensor holds a source active after its last observed contribution.
 *
 * The sensor's own default, 400 ms, spans a packet gap. A speech pause is longer: the median measured
 * on Teams sessions is 550 ms (#1383), so at 400 ms one turn splits into several activations (1.67
 * per turn against 1.13 at 800 ms). 1600 ms starts to merge different turns.
 */
const CSRC_DEFAULT_INACTIVE_MS = 800;
export function resolveCsrcInactiveMs(raw: string | undefined, warn: (m: string) => void = () => { /* silent */ }): number {
  // Blank means "no override": compose, helm and lite pass an unset setting on as an empty string.
  if (raw === undefined || raw.trim() === '') return CSRC_DEFAULT_INACTIVE_MS;
  const n = Number(raw);
  if (!Number.isFinite(n) || n < CSRC_MIN_INACTIVE_MS || n > CSRC_MAX_INACTIVE_MS) {
    warn(`[bot] VEXA_CSRC_INACTIVE_MS=${JSON.stringify(raw)} is not a usable window (finite, ${CSRC_MIN_INACTIVE_MS}..${CSRC_MAX_INACTIVE_MS}ms) — using ${CSRC_DEFAULT_INACTIVE_MS}ms`);
    return CSRC_DEFAULT_INACTIVE_MS;
  }
  return n;
}
const CSRC_RESOLVED_INACTIVE_MS = resolveCsrcInactiveMs(process.env.VEXA_CSRC_INACTIVE_MS, (m) => console.warn(m));

/** Outcome of one enable attempt. `already-on` and `clicked` are successes; `failed` carries WHY,
 *  because "captions never appeared" has two very different causes — the menu path changed, or the
 *  tenant blocks captions — and only the reason distinguishes them on the first live run. */
export interface TeamsCaptionEnableResult {
  outcome: 'already-on' | 'clicked' | 'failed';
  reason?: 'more-button-unreachable' | 'menu-item-not-found' | 'error';
  /** Bounded, human-readable context (the visible menu items, or the error string). */
  detail?: string;
}

/** The typed observation the bridge logs when captions could not be switched on. It mirrors the
 * page-side caption observations' shape so both halves of the CC lane read as one stream in the
 * logs — it is declared HERE rather than imported because the bot may not import the page-side
 * brick (gate:isolation); page code crosses this boundary as plain values only. */
export interface TeamsCaptionsEnableFailedObservation {
  type: 'captions-enable-failed';
  platform: 'teams';
  signal: 'closed-caption';
  reason: 'more-button-unreachable' | 'menu-item-not-found' | 'error';
  attempts: number;
  detail?: string;
  tMs: number;
}

/**
 * Turn Teams live captions ON for the BOT's own session — ported from v0.10.6/v0.10.7
 * `services/vexa-bot/core/src/platforms/msteams/captions.ts` (byte-identical across those tags).
 *
 * Flow, both menu shapes the 0.10 bot met live:
 *   GUEST menu: More → "Captions" (a direct item)
 *   HOST menu:  More → "Language and speech" → "…live captions"
 * The renderer wrapper is checked afterwards, but its ABSENCE is not failure: Teams mounts it only
 * once somebody has spoken, so the authority on whether captions are live is the page-side
 * watcher's `captions-active`, not this function.
 *
 * NEVER throws to the caller and NEVER blocks the join: it is invoked fire-and-forget after the
 * capture path is already wired, an open menu is dismissed with Escape on any failure, and every
 * outcome is a log line.
 */
export async function enableTeamsLiveCaptions(page: Page, log: (m: string) => void = (m) => console.log(m)): Promise<TeamsCaptionEnableResult> {
  const WRAPPER = '[data-tid="closed-caption-renderer-wrapper"]';
  try {
    // The evaluate bodies below run IN THE BROWSER; this file type-checks against the Node lib, so
    // DOM globals are reached through globalThis exactly as the capture wiring does.
    if (await page.evaluate((sel) => !!(globalThis as any).document.querySelector(sel), WRAPPER)) {
      log('[bot] teams-captions: already enabled');
      return { outcome: 'already-on' };
    }
    // Step 1 — open the meeting toolbar's More menu (stable id first, aria-label fallbacks).
    try {
      await page.locator('#callingButtons-showMoreBtn, button[aria-label="More"], button[aria-label="More options"]')
        .first().click({ timeout: 8000 });
    } catch (e) {
      await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
      return { outcome: 'failed', reason: 'more-button-unreachable', detail: String(e).slice(0, 200) };
    }
    await page.waitForTimeout(1000);

    // Step 2 — guest path (a direct "Captions" item) then host path (the submenu).
    const opened = await page.evaluate(() => {
      const doc = (globalThis as any).document;
      const items: any[] = Array.prototype.slice
        .call(doc.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]'))
        .filter((el: any) => el.offsetParent !== null);
      for (const el of items) {
        const text = (el.textContent || '').trim().toLowerCase();
        if (text === 'captions' || text === 'show live captions' || text === 'turn on live captions') {
          el.click();
          return { clicked: (el.textContent || '').trim(), path: 'direct' as const, available: '' };
        }
      }
      for (const el of items) {
        const text = (el.textContent || '').toLowerCase();
        if (text.includes('language') && text.includes('speech')) {
          el.click();
          return { clicked: (el.textContent || '').trim(), path: 'submenu' as const, available: '' };
        }
      }
      return { clicked: null, path: 'none' as const, available: items.map((el: any) => (el.textContent || '').trim().slice(0, 40)).join(' | ') };
    });
    if (!opened.clicked) {
      // The visible menu is carried out verbatim (bounded): when the client renames the item, this
      // line is what tells us the new name instead of another blind live run.
      await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
      return { outcome: 'failed', reason: 'menu-item-not-found', detail: opened.available.slice(0, 300) };
    }
    log(`[bot] teams-captions: clicked "${opened.clicked}" (${opened.path})`);
    await page.waitForTimeout(1000);

    if (opened.path === 'submenu') {
      const sub = await page.evaluate(() => {
        const doc = (globalThis as any).document;
        const items: any[] = Array.prototype.slice
          .call(doc.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]'));
        for (const el of items) {
          if ((el.textContent || '').toLowerCase().includes('live captions') && el.offsetParent) {
            el.click();
            return (el.textContent || '').trim();
          }
        }
        return null;
      });
      log(sub ? `[bot] teams-captions: clicked submenu "${sub}"` : '[bot] teams-captions: live-captions item not in the submenu');
      await page.waitForTimeout(1500);
    }

    const on = await page.evaluate((sel) => !!(globalThis as any).document.querySelector(sel), WRAPPER);
    // The wrapper mounts only once somebody speaks, so "not yet" is not failure — the page-side
    // watcher reports captions-active the moment it appears, and IT is the authority.
    log(on
      ? '[bot] teams-captions: enabled (renderer wrapper present)'
      : '[bot] teams-captions: menu clicked, renderer wrapper not present yet — the watcher will report it');
    return { outcome: 'clicked' };
  } catch (e) {
    await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
    return { outcome: 'failed', reason: 'error', detail: String(e).slice(0, 200) };
  }
}

/**
 * Run the enable flow at join with a short retry, then report. The retry exists because the Teams
 * toolbar is not present the instant the bot lands (the meeting UI settles over a few seconds) —
 * but it is BOUNDED and asynchronous, so a meeting whose tenant blocks captions costs us a few
 * seconds of background clicking and nothing else.
 *
 * A failure is a typed `captions-enable-failed` OBSERVATION on the same log stream as the
 * page-side caption observations — never an exception, never a lifecycle failure. The DOM
 * voice-level watcher is running in parallel throughout and is entirely unaffected by any of this.
 */
export async function runTeamsCaptionEnable(
  page: Page,
  log: (m: string) => void = (m) => console.log(m),
  attempts: number = TEAMS_ENABLE_CAPTIONS_ATTEMPTS,
  waitBetweenMs = 5000,
  /** Tee the typed failure into the fixture as well as the log. Optional: the enable flow must
   *  work identically for a bot that is not taping. */
  onObservation?: (source: string, obs: unknown, tMs?: number) => void,
): Promise<TeamsCaptionEnableResult> {
  let last: TeamsCaptionEnableResult = { outcome: 'failed', reason: 'error', detail: 'not attempted' };
  for (let i = 1; i <= attempts; i++) {
    last = await enableTeamsLiveCaptions(page, log).catch((e): TeamsCaptionEnableResult =>
      ({ outcome: 'failed', reason: 'error', detail: String(e).slice(0, 200) }));
    if (last.outcome !== 'failed') {
      log(`[bot] teams-captions: enable ${last.outcome} on attempt ${i}/${attempts}`);
      return last;
    }
    log(`[bot] teams-captions: enable attempt ${i}/${attempts} failed (${last.reason}) — ${last.detail ?? ''}`);
    if (i < attempts) await page.waitForTimeout(waitBetweenMs).catch(() => { /* page may be closing */ });
  }
  const observation: TeamsCaptionsEnableFailedObservation = {
    type: 'captions-enable-failed',
    platform: 'teams',
    signal: 'closed-caption',
    reason: last.reason ?? 'error',
    attempts,
    detail: last.detail,
    tMs: Date.now(),
  };
  // Same line shape as the page-side caption observations, so the CC lane reads as one stream —
  // and into the fixture beside them, so a tape says whether captions were off because the tenant
  // blocks them or because our menu path rotted.
  log(`[TeamsCaptions] observation ${JSON.stringify(observation)}`);
  try { onObservation?.('teams-captions', observation, observation.tMs); } catch { /* never breaks the join */ }
  log('[bot] teams-captions: could not switch captions on — continuing on the voice-level-outline '
    + 'watcher alone (the join and the transcript are unaffected)');
  return last;
}

/** Document-start script that installs the Teams codec guard from the bundle (every frame). */
export const TEAMS_CODEC_GUARD_INIT =
  `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installTeamsCodecGuard && window.VexaBrowserUtils.installTeamsCodecGuard({}); } catch (e) {}`;

/** A handle to the live browser the bot drives. The composition root closes it on teardown. */
export interface BrowserSession {
  context: BrowserContext;
  page: Page;
  /** The meeting navigation guard (join/navigation.ts): its first top-level refusal, if any. */
  navigation: NavigationGuard;
  close(): Promise<void>;
}

/**
 * Launch the browser the bot joins through. Authenticated bots restore the persistent profile
 * first — from S3, or from meeting-api's `sessionRestoreUrl` for a saved bot account — so they join
 * as a signed-in user; guest bots launch a fresh persistent context.
 * Always uses getJoinBrowserArgs() (the join lane's canonical flag set) merged with the
 * remote-browser auth args, so the page the JoinDriver receives is configured identically to
 * what @vexa/join expects.  // L4 (VM): live-validated against a real meeting.
 */
/** The stored-session platform behind each meeting platform (Jitsi has none). */
const AUTH_PLATFORM: Partial<Record<Invocation['platform'], AuthPlatform>> = {
  google_meet: 'google',
  teams: 'teams',
  zoom: 'zoom',
};

export interface LaunchBrowserOptions {
  /** Whether this run got past sign-in (session/writeback.ts shouldWriteBack). No evidence ⇒ no write-back. */
  signInEvidence?: () => SignInEvidence;
  /** The page capture script of this launch (capture-loader.ts). Absent: the image's file. */
  captureScript?: Promise<CaptureScript>;
}

/** One evidence line about a signed-in Zoom bot's named sign-in cookies (never a value), at `moment`. */
async function logZoomSignInCookies(inv: Invocation, context: BrowserContext, moment: string): Promise<void> {
  if (!inv.authenticated || inv.platform !== 'zoom') return;
  try {
    console.log(`[bot] zoom sign-in cookies ${moment}: ${describeZoomSignInCookies(await context.cookies())}`);
  } catch (e) {
    console.log(`[bot] zoom sign-in cookies ${moment}: unavailable (${String((e as Error)?.name || 'error')})`);
  }
}

export async function launchBrowser(inv: Invocation, opts: LaunchBrowserOptions = {}): Promise<BrowserSession> {
  // Every bot gets its OWN profile dir — concurrent bots sharing one dir die on Chromium's
  // SingletonLock (#478: joining → failed <1s, "Opening in existing browser session").
  // Authenticated: restore the stored session into this bot's dir before launch (index.ts:2313–2347),
  // with the deployment's read-only userdata key — the session profile only (SESSION_PROFILE).
  const dataDir = makeEphemeralProfileDir();
  const s3Config = {
    userdataS3Path: inv.userdataS3Path,
    s3Endpoint: inv.s3Endpoint,
    s3Bucket: inv.s3Bucket,
    s3AccessKey: inv.s3AccessKey,
    s3SecretKey: inv.s3SecretKey,
  };
  // An authenticated browser carries the deployment's stored session: it navigates only to the
  // platform's own domains, and the meeting host must be one of them (checked before the stored
  // session is restored — a host outside them refuses the launch). Its sites are isolated from each other
  // (--site-per-process). A guest browser is neither (a Jitsi meeting may be on any host).
  const authDomains = inv.authenticated
    ? authenticatedNavigationDomains(AUTH_PLATFORM[inv.platform] ?? null, inv.meetingUrl)
    : null;
  // Every browser — guest or signed in — navigates only to the meeting platform's hosts and the
  // meeting's own host, and only to public (or operator-listed) addresses. A meeting on a host of the
  // organisation's choosing (Jitsi, a Zoom front door) is resolved and checked here, before launch,
  // and Chromium is pinned to the checked address. A refusal fails the launch with a
  // `meeting_host_refused` reason (the composition root drives it to a clean terminal failed).
  const navigationPolicy = meetingNavigationPolicy(inv.platform, inv.meetingUrl ?? null, inv.meetingHostAllow);
  const pinArgs = await pinMeetingHostArgs(navigationPolicy);
  if (inv.authenticated && (inv.sessionRestoreUrl || inv.userdataS3Path)) {
    // Fail-loud restore: an unreachable/misconfigured store, or a refused/off-contract answer from
    // meeting-api, surfaces as a typed SessionSyncError naming the session-restore step (the
    // composition root drives it to a clean terminal failed) — an authenticated bot never silently
    // proceeds to join signed-out on a failed restore. A saved bot account's profile comes over HTTP
    // (sessionRestoreUrl, session/restore.ts) and is the whole profile: the store is not mixed in.
    try {
      if (inv.sessionRestoreUrl) await restoreSession(inv, dataDir);
      else syncBrowserDataFromS3(s3Config, dataDir);
    } catch (e) {
      removeProfileDir(dataDir);
      throw e;
    }
    cleanStaleLocks(dataDir);
  }

  // getAuthenticatedBrowserArgs() is the minimal clean set remote-browser uses for signed-in
  // joins; getJoinBrowserArgs() adds the fake-device / autoplay flags the join lane needs. The
  // join args win on conflict (later wins in Chromium arg parsing).
  // The join flags include --incognito (right for a guest: nothing of one meeting reaches the
  // next). A signed-in bot runs on its restored profile, which an incognito window never reads.
  const joinArgs = inv.authenticated ? withStoredSession(getJoinBrowserArgs()) : getJoinBrowserArgs();
  const baseArgs = [...getAuthenticatedBrowserArgs(), ...joinArgs];
  const args = [
    ...(authDomains ? withSiteIsolation(baseArgs) : baseArgs), ...pinArgs,
    // The meeting fills the display when the display is what is recorded.
    ...(wantsVideoCapture(inv) ? ['--window-position=0,0', '--window-size=1920,1080', '--start-fullscreen'] : []),
    // Telemost's call frame lives inside a messenger shell that gives it whatever width the window
    // leaves: at Chromium's default window on the bare Xvfb that is 549 px, and the share layout
    // then carries no participant strip — no outline, no slot, no VAD. Witnessed live for Telemost
    // only; the other platforms were validated at the default window and keep it.
    ...(inv.platform === 'telemost' ? getDisplayFillBrowserArgs() : []),
  ];
  const { context, page } = await launchPersistentBrowser({ dataDir, args, ownSignals: true });   // signals.ts leaves first
  // What the stored profile gives Chromium, before any navigation (the launch only blanked its page).
  await logZoomSignInCookies(inv, context, 'at launch (restored profile, before navigation)');
  const navigation = await guardMeetingNavigation(context, navigationPolicy);

  // ...and its navigations are held to those domains from before the first one.
  if (inv.authenticated) {
    await restrictNavigation(context, authDomains ?? []);
  }

  // Voice-agent gate the page reads to decide whether to keep the mic hot (production parity).
  await context.addInitScript(`window.__vexa_voice_agent_enabled = ${!!inv.voiceAgentEnabled};`);
  // Inject the page-side capture bundle on every navigation (defines window.VexaBrowserUtils).
  await context.addInitScript(await (opts.captureScript ?? { path: BROWSER_UTILS_PATH })).catch(() => {
    // The bundle may be loaded by other means in some images; capture wiring degrades to the
    // inline fallback below. Never fatal at launch.
  });

  // #593 A1: a page-context global fault logger, installed at document-start on EVERY frame/nav so
  // gmeet + teams + zoom all inherit it. Before this, the only error-shaped line on the bot's stdout
  // for a Teams join was the platform's OWN `Unhandled rejection {isTrusted:true}` — a bare DOM Event
  // that misdirected #593 (it's Teams' VQE worklet, unrelated to our Node throw). This handler names
  // the actual reason (message + stack) AND, for a bare Event, its type/target — so the {isTrusted}
  // line is finally identified rather than mistaken for the cause. Non-fatal at launch (like neighbors).
  await context.addInitScript(`(() => {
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
  })();`).catch(() => { /* never fatal at launch */ });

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
    await context.addInitScript(
      `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installRemoteAudioHook && window.VexaBrowserUtils.installRemoteAudioHook({}); } catch (e) {}`,
    ).catch(() => { /* non-fatal */ });
  }
  // Telemost's WHO: the media engine's own slot VAD, read off the call frame's signalling socket —
  // which exists from the first moments of the call, so the tap must be in place at document start,
  // like the audio hook above. Every frame gets it; only the engine socket is read.
  if (inv.platform === 'telemost') {
    await context.addInitScript(
      `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installTelemostSignalTap && window.VexaBrowserUtils.installTelemostSignalTap(); } catch (e) {}`,
    ).catch(() => { /* non-fatal: the watcher falls back to the tiles */ });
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

  return {
    context,
    page,
    navigation,
    async close() {
      const writeBackWanted = inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl);
      // What a write-back would save, read while the context is still open.
      if (writeBackWanted) await logZoomSignInCookies(inv, context, 'before write-back');
      await context.close().catch(() => { /* best-effort */ });
      // Write-back on clean teardown (#725): Google rotates session cookies during use, so the
      // durable copy is refreshed from the LIVE profile dir after the context flushes — the next
      // spawn restores the freshest state instead of a decaying snapshot. The bot's userdata key is
      // read-only: the session profile goes to meeting-api at the invocation's sessionWritebackUrl
      // (MeetingToken), which stores only SESSION_PROFILE paths and only from the live authenticated
      // session; no URL in the invocation, no write-back. Clean teardown only: a
      // SIGKILL never reaches close(), so a hard-killed meeting keeps the last durable copy.
      // Failures are attributed warnings, one bounded attempt — teardown never hangs on it.
      // Only a bot that got past sign-in writes back (lobby reached or admitted): one that sat on the
      // sign-in page holds a signed-out cookie set and would overwrite the account's good one.
      if (inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl)
        && !shouldWriteBack(inv.authenticated, opts.signInEvidence?.() ?? { lobbyReached: false, admitted: false })) {
        console.log('[bot] session write-back withheld: this run never got past sign-in (no lobby, no admission)');
      } else if (inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl)) {
        try {
          const r = await writeBackSession(inv, dataDir);
          console.log(r.skipped
            ? `[bot] session write-back skipped: ${r.skipped}`
            : `[bot] session write-back: ${r.sent} session file(s) accepted by meeting-api`);
        } catch (e) {
          console.error(`[bot] session write-back failed (durable copy stays at last restore): ${String(e)}`);
        }
      }
      removeProfileDir(dataDir);   // per-bot dir — leaking one per bot fills the disk in vexa-lite
    },
  };
}

/** Where the meeting's media, controls and chat are. Jitsi may be embedded in an <iframe>, which the
 *  page's own evaluate() does not reach. Telemost renders the call, its WebRTC peers and the
 *  participants' <audio> elements in a same-origin iframe inside the messenger shell. Every other
 *  platform is the page itself. The `exposeFunction` bindings and the init scripts reach every frame. */
async function meetingFrame(page: Page, inv: Invocation): Promise<Page> {
  if (inv.platform === 'jitsi') return await resolveConferenceFrame(page);
  if (inv.platform === 'telemost') return telemostCallFrame(page as any) as unknown as Page;
  return page;
}

/**
 * Wire the page-side capture to pipeline.feedAudio. Exposes the Node bridge binding
 * `__vexaPerSpeakerAudioData(speakerIndex, samples[], tsMs?)` and starts the in-page capture
 * (preferring the shared VexaBrowserUtils module, with production's inline fallback). For the
 * mixed lane (Zoom/Teams) it instead pumps the single mixed stream + active-speaker hints.
 * Returns a stop fn that tears the page-side capture down.
 *   // L4 (VM): live-validated against a real meeting.
 *   Ported from services/vexa-bot/core/src/index.ts:1930, 1947–1957, 1598–1605.
 */
export async function startCaptureBridge(
  page: Page,
  inv: Invocation,
  pipeline: BotPipeline,
  telemetry?: TelemetrySink,
  /** In-meeting chat sink (google_meet + jitsi) — each captured chat message crosses here;
   *  the composition root publishes it as a transcript.v1 `source:'chat'` segment. */
  onChat?: (sender: string, text: string) => void,
  /** Active-phase silence signal. It remains unavailable until page capture reports ready. */
  activity?: RemoteAudioActivityTap,
  /** Who is in the room and who the platform shows speaking, for the meeting record. */
  participants?: ParticipantObserver,
): Promise<() => Promise<void>> {
  const mixed = isMixedLanePlatform(inv.platform);
  const perTrack = isPerTrackLanePlatform(inv.platform);   // Zoom + Nextcloud Talk: per-track through the per-channel lane
  const useMix = mixed && !perTrack;                        // Teams/Jitsi: the pyannote mixed lane
  const jitsi = inv.platform === 'jitsi';
  const telemost = inv.platform === 'telemost';
  const lane: 'gmeet' | 'mixed' = mixed ? 'mixed' : 'gmeet';
  const target = await meetingFrame(page, inv);

  // ── O-TEL-1 raw-signal tap (a DUAL-sink) ──────────────────────────────────────────────────
  // When a TelemetrySink is wired, tee each raw frame to it BEFORE the pipeline consumes it, so a
  // live bug's exact signal is stored as captured-signal.v1 and replays offline (O-TEL-2). The tap
  // is OPTIONAL + zero-overhead when unset (makeTelemetryTap short-circuits to a single truthiness
  // check), so the proven capture path is byte-for-byte unchanged. captureFrame is fire-and-forget.
  const tee = makeTelemetryTap(lane, telemetry);
  const observeRemoteAudio = makeRemoteAudioEnergyTap(activity);

  // ── Node-side frame sink: one capture.v1 frame crossing the Playwright boundary. ──
  // The page serializes PCM as a plain number[] (Array.from(Float32Array)); we restore the
  // Float32Array and stamp the capture time if the page didn't supply one (production stamps
  // Date.now() on the Node side — index.ts:1598–1605).
  const onPerSpeakerAudio = (speakerIndex: number, samples: number[], tsMs?: number): void => {
    const pcm = new Float32Array(samples);
    const ts = tsMs ?? Date.now();
    observeRemoteAudio(pcm);
    tee(speakerIndex, pcm, ts);                                 // O-TEL-1: tap BEFORE the pipeline
    // Teams/Jitsi (useMix): one combined stream → the pyannote mixed lane. Zoom + gmeet: per-channel —
    // an unbound track (name not yet resolved) arrives with no name → the per-channel lane opens the
    // turn UNKNOWN and upgrades it the moment the resolver binds (gmeet-pipeline onset-adopt); the
    // named path is __vexaNamedAudioData.
    if (useMix) pipeline.feedMixedAudio(pcm, ts);
    else pipeline.feedAudio(speakerIndex, undefined, pcm, ts);
  };
  // gmeet: the v1 producer stamps the glow name page-side; this named variant carries it through.
  const onNamedAudio = (channel: number, glowName: string | undefined, samples: number[], tsMs?: number): void => {
    const pcm = new Float32Array(samples);
    const ts = tsMs ?? Date.now();
    observeRemoteAudio(pcm);
    tee(channel, pcm, ts, glowName);                            // O-TEL-1: tap BEFORE the pipeline
    pipeline.feedAudio(channel, glowName, pcm, ts);
  };
  // mixed lane "who is lit" hint (Zoom/Teams active-speaker → the namer's time window).
  // Epoch-clock-guarded + counted; see makeSpeakerHintSink for the clock contract.
  const { sink: onSpeakerHint, crossed: hintsBridgeCrossed } = makeSpeakerHintSink(
    pipeline, undefined, telemetry,
    (name, tMs, isEnd) => participants?.speaking(name, tMs, isEnd),
  );
  // Teams live captions: Teams' own ASR names the speaker, which is a second, independent naming
  // source beside the voice-level outline. The AUTHOR (never the text) is now offered to the lane
  // as evidence for a transport TRACK — still not to pipeline.recordHint, because a caption is not
  // a turn and the binder's per-turn window is exactly the machinery the track spine avoids.
  const { sink: onTeamsCaption, count: captionsBridgeCrossed } = makeTeamsCaptionSink(
    telemetry, undefined, undefined,
    mixed ? (name, tMs) => pipeline.recordCaptionName?.(name, tMs) : undefined,
  );
  // The transport sensor's edges (mixed lane, every platform): RTP contributing-source
  // activations/deactivations. They are stored AND fed to the lane, where they are the turn SPINE —
  // never a name. A1 deliberately stopped short of this hop; A2 is the hop.
  const { sink: onCsrc, crossed: csrcBridgeCrossed } = makeCsrcSink(
    telemetry, undefined,
    mixed ? (ev) => pipeline.recordTransportEvent?.(ev) : undefined,
    activity,
  );
  // Every typed observation the capture path produces, teed to the fixture instead of dying with
  // the pod. Page-side producers call __vexaObservation alongside their existing log line; the
  // Node-side ones (the caption-enable outcome) call this sink directly.
  const { sink: onObservation, crossed: obsBridgeCrossed } = makeObservationSink(
    lane, telemetry, undefined,
    mixed || participants ? (name, tMs) => {
      if (mixed) pipeline.recordRosterName?.(name, tMs);
      participants?.seen(name, tMs);
    } : undefined,
    mixed ? (named, participants, tMs) => pipeline.recordRosterCoverage?.(named, participants, tMs) : undefined,
  );
  // C1: the four hint hops on one periodic, cumulative counter line —
  // page-emitted lives in the page console ([TeamsSpeakers]/[JitsiSpeakers] logs);
  // bridge-crossed / pipeline-received / binder matched|missed are Node-side.
  // Only the pyannote mixed lane exposes hintCounters (the binder's hop tally). The per-channel
  // lane names tracks page-side (the resolver), so there is no binder to count — skip the line.
  const countersTimer = pipeline.hintCounters ? setInterval(() => {
    const c = pipeline.hintCounters;
    console.log(`[bot] hint-counters bridge-crossed=${hintsBridgeCrossed()} pipeline-received=${c?.received ?? 0} binder-matched=${c?.matched ?? 0} binder-missed=${c?.missed ?? 0} teams-captions=${captionsBridgeCrossed()} csrc-crossed=${csrcBridgeCrossed()} observations=${obsBridgeCrossed()}`);
  }, 30_000) : null;
  countersTimer?.unref?.();   // observability only — never holds the process open

  await page.exposeFunction('__vexaPerSpeakerAudioData', onPerSpeakerAudio).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  await page.exposeFunction('__vexaNamedAudioData', onNamedAudio).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaSpeakerHint', onSpeakerHint).catch(() => { /* optional */ });
  // gmeet: the tile glow as a meeting-record observation. It never reaches the pipeline — this lane
  // names a channel from the glow stamped on its audio, not from hints.
  await page.exposeFunction('__vexaParticipantSeen', (name: string): void => {
    participants?.seen(name, Date.now());
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaParticipantSpeaking', (name: string, isEnd: boolean): void => {
    participants?.speaking(name, Date.now(), isEnd === true);
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaTeamsCaption', onTeamsCaption).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaCsrc', onCsrc).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaObservation', onObservation).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaRemoteAudioReady', (): void => activity?.ready()).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  // #1192: how many remote streams the mix is CURRENTLY connected to and receiving from. Frame
  // arrival alone cannot separate an emptied room and a dead capture chain; this is the bit that
  // separates them, and it exists only on the page. Optional by design — the gmeet lane never
  // calls it, so its aloneness behaviour is unchanged.
  await page.exposeFunction('__vexaStreamPresence', (count: number, quiet = false): void => {
    activity?.observeStreamPresence?.(count, inv.platform === 'teams' && quiet === true);
  }).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  // The Teams roster's head count, once per scan. Optional like stream presence: a lane with no
  // roster never calls it, and its aloneness decision then rests on audio alone.
  await page.exposeFunction('__vexaRosterScan', (scan: RosterScan): void => activity?.observeRosterScan?.(scan)).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  // In-meeting chat (google_meet + jitsi readers) → the embedder's sink (a transcript.v1 `chat`
  // segment at the composition root).
  await page.exposeFunction('__vexaChatMessage', (sender: string, text: string): void => {
    try { onChat?.(sender, text); } catch (e) { console.error(`[bot] chat sink rejected: ${String(e)}`); }
  }).catch(() => { /* optional */ });

  // ── Start the page-side capture (VexaBrowserUtils preferred; production inline fallback). ──
  // The body of this callback runs IN THE BROWSER (Playwright serializes it); DOM globals are
  // reached via globalThis (this file type-checks against the Node lib — no DOM types here).
  await target.evaluate(async ({ isMixed, isPerTrack, isJitsi, isTelemost, isTeams, isZoom, talkTiles, botName, mainAudioGraceMs, mainAudioSilenceMs, mainAudioEnergyRms, csrcInactiveMs, keepRoster }) => {
    const w = (globalThis as any) as Record<string, any>;
    // Who is in the room, silent people included, for a deployment that keeps it. Zoom and Jitsi only:
    // the Google Meet and Teams watchers report their own rosters.
    const watchRoster = (names: () => string[]) => {
      if (!keepRoster || w.__vexaRosterTimer) return;
      const report = () => { try { for (const n of names()) void w.__vexaParticipantSeen?.(n); } catch { /* never breaks capture */ } };
      w.__vexaRosterTimer = (globalThis as any).setInterval(report, 10_000);
      report();
    };
    if (isMixed) {
      // Zoom/Teams/Jitsi ride the WebRTC hook (installRemoteAudioHook, installed pre-nav), which mirrors
      // each remote participant's audio track into w.__vexaCapturedRemoteAudioStreams AND into a hidden
      // <audio data-vexa-injected> element (that latter copy is what the recorder taps — untouched by
      // either path below). Two transcription topologies split here:
      //   • PER-TRACK (Zoom — confirmed live: multi-stream, stable per-participant, 0 teardowns): capture
      //     EACH track on its OWN channel and name it from the active-speaker hints, through the SAME
      //     per-channel, name-at-onset engine Google Meet uses. A track = one speaker (ground truth), so
      //     overlap is separated by the tracks themselves.
      //   • MIXED (Teams/Jitsi — per-track topology NOT yet witnessed; Teams may use remapped active-
      //     speaker SLOTS): combine every track into ONE stream and let @vexa/mixed-pipeline (pyannote)
      //     re-separate speakers, named by time-windowed hints. Kept until each platform's streams are
      //     seen live (streams ≈ participants → safe to flip to per-track; streams ≫ participants → slots).
      if (isPerTrack) {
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
              w.logBot?.('[pertrack] bound ch=' + ch + ' → ' + name + ' (' + votes + ' votes)');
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
          log: (m: string) => w.logBot?.('[ZoomSpeakers] ' + m),
          onSpeakerChange: (name: string | null) => {
            const tMs = Date.now();
            if (name) { w.__vexaTrackNamer?.onSpeak(name, tMs, false); w.__vexaSpeakerHint?.(name, tMs, false); }
            else if (lastActive) { w.__vexaTrackNamer?.onSpeak(lastActive, tMs, true); w.__vexaSpeakerHint?.(lastActive, tMs, true); }
            lastActive = name;
          },
        });
      }
      if (isZoom) watchRoster(() => (w.__vexaZoomSpeakers?.getState?.().tiles ?? [])
        .map((t: { name: string }) => t.name).filter((n: string) => n !== botName));
      return;
      }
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
        const connected = (w.__vexaMixStreamRefs || []) as Array<any>;
        const known = connected.length ? connected : (w.__vexaCapturedRemoteAudioStreams || []) as Array<any>;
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
        try { w.__vexaStreamPresence?.(live, quiet); } catch { /* presence must never break capture */ }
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
            // because that demotion needs ENERGETIC audio to fire. Latch the verdict once (so the
            // pick cannot oscillate as the fallback's own audio arrives) and keep reporting it.
            const provedSilent = w.VexaBrowserUtils?.mainAudioProvedSilent;
            if (!w.__vexaTeamsMainAudioDead && provedSilent?.({
              captureStartedMs: w.__vexaMixCaptureStartedMs ?? null,
              energeticMs: w.__vexaMixEnergeticMs || 0,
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
            }
            const sel = select(streams, {
              firstMissMs: w.__vexaTeamsNoMainSince ?? null,
              nowMs: Date.now(),
              graceMs: mainAudioGraceMs,
              mainAudioSilent: !!w.__vexaTeamsMainAudioDead,
              mainAudioCapturedMs: w.__vexaMixCaptureStartedMs ? Date.now() - w.__vexaMixCaptureStartedMs : 0,
            });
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
        for (const s of streams) {
          if (!s || w.__vexaMixSeen.has(s.id)) continue;
          try {
            w.__vexaMixCtx.createMediaStreamSource(s).connect(w.__vexaMixDest);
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

      if (isTeams) {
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
              w.logBot?.('[TeamsSpeakers] observation ' + JSON.stringify(o));
              w.__vexaObservation?.('teams-speakers', o, Date.now());
            },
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
      if (isJitsi) {
        // Jitsi contributes the WHO + chat signals the mixed audio can't carry:
        // dominant-speaker changes name the pyannote clusters ('dom-active' hints),
        // and chat messages cross to the Node side as transcript `chat` segments.
        if (w.VexaBrowserUtils?.createJitsiSpeakers && !w.__vexaJitsiSpeakers) {
          w.__vexaJitsiSpeakers = w.VexaBrowserUtils.createJitsiSpeakers({
            selfName: botName,
            log: (m: string) => w.logBot?.('[JitsiSpeakers] ' + m),
            onSpeaking: (name: string, _id: string, isEnd: boolean, tMs: number) =>
              w.__vexaSpeakerHint?.(name, tMs, isEnd),
          });
        }
        watchRoster(() => w.__vexaJitsiSpeakers?.getRoster?.() ?? []);
        if (w.VexaBrowserUtils?.createJitsiChat && !w.__vexaJitsiChat) {
          w.__vexaJitsiChat = w.VexaBrowserUtils.createJitsiChat({
            log: (m: string) => w.logBot?.('[JitsiChat] ' + m),
            onMessage: (m: { sender: string; text: string }) => w.__vexaChatMessage?.(m.sender, m.text),
          });
        }
      }
      if (isTelemost) {
        // Telemost contributes the WHO signal the mixed audio can't carry: speaking tiles name
        // the pyannote clusters ('dom-active' hints).
        if (w.VexaBrowserUtils?.createTelemostSpeakers && !w.__vexaTelemostSpeakers) {
          w.__vexaTelemostSpeakers = w.VexaBrowserUtils.createTelemostSpeakers({
            selfName: botName,
            log: (m: string) => w.logBot?.('[TelemostSpeakers] ' + m),
            onSpeaking: (name: string, _id: string, isEnd: boolean, tMs: number) =>
              w.__vexaSpeakerHint?.(name, tMs, isEnd),
          });
        }
      }
      // (Zoom's watcher lives in the per-track branch above — it feeds the resolver, not the mix.)
      return;
    }
    // gmeet lane: the chat reader (opens the chat panel itself; the bot's own lines are skipped),
    // then per-channel capture + glow attribution (the SAME module the extension runs).
    if (w.VexaBrowserUtils?.createGmeetChat && !w.__vexaGmeetChat) {
      w.__vexaGmeetChat = w.VexaBrowserUtils.createGmeetChat({
        selfName: botName,
        log: (m: string) => w.logBot?.('[GmeetChat] ' + m),
        onMessage: (m: { sender: string; text: string }) => w.__vexaChatMessage?.(m.sender, m.text),
      });
    }
    if (w.VexaBrowserUtils?.createGmeetCapture && !w.__vexaGmeetCapture) {
      w.__vexaGmeetSpeakers = w.__vexaGmeetSpeakers
        ?? w.VexaBrowserUtils.createGmeetSpeakers?.({
          log: (m: string) => w.logBot?.('[PerSpeaker] ' + m),
          onParticipant: (name: string) => { void w.__vexaParticipantSeen?.(name); },
          onSpeaking: (name: string, isEnd: boolean) => { void w.__vexaParticipantSpeaking?.(name, isEnd); },
        });
      w.__vexaGmeetCapture = w.VexaBrowserUtils.createGmeetCapture({
        log: (m: string) => w.logBot?.('[PerSpeaker] ' + m),
        onAudio: (index: number, pcm: Float32Array) => {
          w.__vexaGmeetSpeakers?.reportTrackAudio?.(index);
          // Bind the glow name at capture time (the v1 producer's inversion): exactly-one-lit ⇒ name.
          const lit: string[] = w.__vexaGmeetSpeakers?.litNames?.() ?? [];
          const glow = lit.length === 1 ? lit[0] : undefined;
          if (glow) w.__vexaNamedAudioData(index, glow, Array.from(pcm), Date.now());
          else w.__vexaPerSpeakerAudioData(index, Array.from(pcm), Date.now());
        },
      });
      await w.__vexaGmeetCapture.start();
      await w.__vexaRemoteAudioReady?.();
    }
  }, { isMixed: mixed, isPerTrack: perTrack, isJitsi: jitsi, isTelemost: telemost, isTeams: inv.platform === 'teams', isZoom: inv.platform === 'zoom',
      talkTiles: inv.platform === 'nextcloud_talk' ? { tileSelector: talkTileSelector, nameSelector: talkTileNameSelector } : null,
      botName: inv.botName,
      // How long the Teams lane waits for the server mix before capturing every track instead.
      mainAudioGraceMs: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_GRACE_MS || 15000),
      // How long a PICKED mix may stay wholly silent before the lane abandons it for every track.
      mainAudioSilenceMs: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_SILENCE_MS || 20000),
      mainAudioEnergyRms: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_ENERGY_RMS || 0.006),
      csrcInactiveMs: CSRC_RESOLVED_INACTIVE_MS, keepRoster: !!participants }).catch((e) => {
    console.error(`[bot] capture bridge: page-side start failed: ${String(e)}`); // L4: surfaces only on the VM
  });

  // Captions are OFF by default now: the bot does not touch the meeting's UI to get a name source
  // it was measured not to need (see TEAMS_ENABLE_CAPTIONS). Opt back in with
  // VEXA_TEAMS_ENABLE_CAPTIONS=1; the reader still consumes captions a meeting already has on.
  if (inv.platform === 'teams' && TEAMS_ENABLE_CAPTIONS) {
    void runTeamsCaptionEnable(page, undefined, undefined, undefined, onObservation)
      .catch(() => { /* the helper already swallows + observes */ });
  }

  // Stop fn: tear the page-side capture down on teardown (best-effort; the page may be closing).
  return async () => {
    if (countersTimer) clearInterval(countersTimer);
    activity?.unavailable();
    await target.evaluate(() => {
      const w = (globalThis as any) as Record<string, any>;
      try { w.__vexaGmeetCapture?.stop?.(); } catch { /* best-effort */ }
      try { w.__vexaGmeetChat?.destroy?.(); w.__vexaGmeetChat = null; } catch { /* best-effort */ }
      try { if (w.__vexaTeamsHealthTimer) { (globalThis as any).clearInterval(w.__vexaTeamsHealthTimer); w.__vexaTeamsHealthTimer = null; } } catch { /* */ }
      try { w.__vexaTeamsSpeakers?.destroy?.(); w.__vexaTeamsSpeakers = null; } catch { /* best-effort */ }
      // destroy() flushes a caption still mid-refinement as stable:false — the meeting's last
      // words survive here or nowhere, which is why the flush lives in the stop path.
      try { w.__vexaTeamsCaptions?.destroy?.(); w.__vexaTeamsCaptions = null; } catch { /* best-effort */ }
      // destroy() flushes a deactivation for every source still active, so the meeting's last turn
      // closes in the tape instead of dangling open — the caption reader's flush, for the same
      // reason: the tail survives here or nowhere.
      try { w.__vexaCsrcPoll?.destroy?.(); w.__vexaCsrcPoll = null; } catch { /* best-effort */ }
      try { w.__vexaCodecWatch?.stop?.(); w.__vexaCodecWatch = null; } catch { /* best-effort */ }
      try { w.__vexaJitsiSpeakers?.destroy?.(); w.__vexaJitsiSpeakers = null; } catch { /* best-effort */ }
      try { w.__vexaJitsiChat?.destroy?.(); w.__vexaJitsiChat = null; } catch { /* best-effort */ }
      try { w.__vexaTelemostSpeakers?.destroy?.(); w.__vexaTelemostSpeakers = null; } catch { /* best-effort */ }
      try { w.__vexaZoomSpeakers?.destroy?.(); w.__vexaZoomSpeakers = null; } catch { /* best-effort */ }
      try { if (w.__vexaMixRescan) { (globalThis as any).clearInterval(w.__vexaMixRescan); w.__vexaMixRescan = null; } } catch { /* */ }
      try {
        if (w.__vexaTrackCaps) {
          for (const e of w.__vexaTrackCaps.values()) {
            try { if (e?.proc) { e.proc.disconnect(); e.proc.onaudioprocess = null; } e?.src?.disconnect(); } catch { /* */ }
          }
          w.__vexaTrackCaps = null;
        }
      } catch { /* best-effort */ }
      try { w.__vexaTrackCtx?.close?.(); w.__vexaTrackCtx = null; } catch { /* best-effort */ }
      try { if (w.__vexaMixedCapture && typeof w.__vexaMixedCapture.stop === 'function') w.__vexaMixedCapture.stop(); } catch { /* best-effort */ }
      try { w.__vexaMixCtx?.close?.(); } catch { /* best-effort */ }
      try { w.__vexaGmeetSpeakers?.destroy?.(); } catch { /* best-effort */ }
    }).catch(() => { /* page already gone */ });
  };
}

/**
 * The one cheap repair the deaf-capture guard may attempt (#1192): drop the mixed-lane capture so
 * the rescan already running every 2s re-creates it over the SAME mix. Nothing is torn down that
 * the rescan does not rebuild — the AudioContext, the destination and the connected sources all
 * stay — and a successful restart calls `__vexaRemoteAudioReady` again, which re-arms the silence
 * window from the moment the bot could hear again.
 *
 * Best-effort and side-effect-free where it does not apply: the gmeet lane has no rescan, and a
 * closing page just rejects the evaluate. Returns whether a restart was actually requested.
 */
export async function restartMixedCapture(page: Page): Promise<boolean> {
  // The capture runs in the frame it was started in; every other frame answers false, or not at all.
  const answers = await Promise.all(framesOf(page).map((frame) => askFrame(frame, requestMixedCaptureRestart, null)));
  return answers.includes(true);
}

/** Runs in the frame. */
function requestMixedCaptureRestart(): boolean {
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

/**
 * Start the page-side recording tap → recording.v1 chunks → the BotRecordingSink.  // L4 (VM).
 *
 * The MediaRecorder loop lives in @vexa/record-chunker (bundled into window.VexaBrowserUtils, like
 * the capture bricks). It records the meeting's combined audio mix, base64-encodes each timeslice,
 * and hands it to `onChunk`. We bridge those chunks over the Playwright boundary to `recording.chunk`
 * using the SAME key the orchestrator closes with (`platform/native`); the sink uploads each chunk to
 * meeting-api the moment it arrives (#491/#412 — every finished part is durable before the meeting
 * ends), and the master is assembled server-side on read. The trailing empty is_final chunk (on
 * stop) is the COMPLETED signal. Started post-admission (on the live meeting page, where the
 * participant <audio> elements exist), exactly like the capture bridge.
 */
export async function startRecording(page: Page, inv: Invocation, recording: BotRecordingSink): Promise<() => Promise<void>> {
  const key = `${inv.platform}/${inv.nativeMeetingId ?? inv.connectionId ?? 'session'}`;
  const target = await meetingFrame(page, inv);
  // Recording part interval (ms): the MediaRecorder timeslice = the durable-upload granularity.
  // Env-overridable (VEXA_RECORDING_TIMESLICE_MS) so a live multi-part run can shrink it to land
  // ≥2 parts in a short meeting (#509 A5); default 15000 (production parity). Each timeslice is a
  // chunk uploaded the moment it is produced (recording/chunk-sink.ts sink), so a SIGKILL leaves every
  // finished part durable (#412). Invalid / non-positive values fall back to the default.
  const timesliceMs = recordingTimesliceMs();
  // Node-side: decode one base64 recording.v1 chunk → the per-chunk upload sink. mimeType→format.
  await page.exposeFunction('__vexaRecordingChunk', (base64: string, chunkSeq: number, isFinal: boolean, mimeType: string, startedAtMs?: number, info?: ChunkInfo): void => {
    const bytes = base64 ? new Uint8Array(Buffer.from(base64, 'base64')) : new Uint8Array(0);
    const format: RecordingMasterFormat = /wav/i.test(mimeType) ? 'wav' : 'webm';
    recording.chunk(key, chunkSeq, isFinal, format, bytes, startedAtMs, info);
  }).catch((e: Error) => { if (!String(e.message).includes('already registered')) throw e; });

  // Page-side: start the generic recording tap (finds + combines the page audio elements) — in the
  // frame the participants' <audio> lives in.
  await target.evaluate(async (timesliceMs) => {
    const w = (globalThis as any) as Record<string, any>;
    if (w.VexaBrowserUtils?.createRecordingTap && !w.__vexaRecordingTap) {
      let recordingStartedAtMs: number | undefined;
      w.__vexaRecordingTap = w.VexaBrowserUtils.createRecordingTap({
        onStarted: () => { recordingStartedAtMs = Date.now(); },
        timesliceMs,
        onChunk: async (c: { base64: string; chunkSeq: number; isFinal: boolean; mimeType: string } & ChunkInfo) => {
          try { await w.__vexaRecordingChunk(c.base64, c.chunkSeq, c.isFinal, c.mimeType, recordingStartedAtMs, { part: c.part, stopped: c.stopped }); return true; }
          catch { return false; }
        },
      });
      await w.__vexaRecordingTap.start();
    }
  }, timesliceMs).catch((e) => {
    recording.startFailed(e);
    console.error(`[bot] recording bridge: page-side start failed: ${String(e)}`);
  });

  // Stop fn: stop the recorder so it flushes the final (isFinal) chunk → master assembly.
  return async () => {
    await target.evaluate(async () => {
      const w = (globalThis as any) as Record<string, any>;
      try { await w.__vexaRecordingTap?.stop?.(); } catch { /* best-effort */ }
    }).catch(() => { /* page already gone */ });
  };
}

/**
 * The SPEAK path — inject TTS audio into the bot's mic.  // L4 (O6/VM).
 *
 * A PulseAudio chain `tts_sink → virtual_mic` is what Chromium captures as its microphone
 * (entrypoint.sh, Lite's vexa-bot-launch). The queue and its rules — one utterance at a time, a
 * capped queue, stop clears it, the meeting-UI mic READ before it is clicked, ids on every line — are
 * speak-controller.ts (#1866 C3). This half supplies its two ports: the page's mic control (the join
 * module's per-platform selectors, read in the page, judged by `micStateFromControl`) and the TTS
 * player (tts-playback.ts). Speaking is gated on inv.voiceAgentEnabled.
 */
export type { SpeakController } from '../recording/speak-controller.js';

export function createSpeakController(page: Page, inv: Invocation): SpeakController {
  const selectors = micButtonSelectors(inv.platform);
  // Runs IN THE BROWSER; reach the DOM via globalThis (no DOM types in this Node-typed file). Every
  // visible control the selectors match, in a stable order, with what its label says.
  const controls = async () => (await meetingFrame(page, inv)).evaluate((sels: string[]) => {
    const doc = (globalThis as any).document;
    const seen = new Set<unknown>();
    const out: { label: string; pressed: string | null }[] = [];
    for (const sel of sels) {
      for (const el of Array.from(doc?.querySelectorAll(sel) ?? []) as any[]) {
        if (seen.has(el)) continue;
        seen.add(el);
        const r = el.getBoundingClientRect?.();
        if (r && (r.width === 0 || r.height === 0)) continue;
        out.push({ label: el.getAttribute('aria-label') || el.getAttribute('data-tooltip') || '',
                   pressed: el.getAttribute('aria-pressed') });
      }
    }
    return out;
  }, selectors).catch(() => [] as { label: string; pressed: string | null }[]);

  // The mic toggle is the first control whose label says on or off (Meet's device-settings button
  // also mentions the microphone and says neither).
  const mic: MicPort = {
    async read(): Promise<MicState> {
      for (const c of await controls()) {
        const state = micStateFromControl(c.label, c.pressed);
        if (state !== 'unknown') return state;
      }
      return 'unknown';
    },
    async toggle(): Promise<void> {
      const states = (await controls()).map((c) => micStateFromControl(c.label, c.pressed));
      const index = states.findIndex((s) => s !== 'unknown');
      if (index < 0) return;
      await (await meetingFrame(page, inv)).evaluate(({ sels, index }: { sels: string[]; index: number }) => {
        const doc = (globalThis as any).document;
        const seen = new Set<unknown>();
        const visible: any[] = [];
        for (const sel of sels) {
          for (const el of Array.from(doc?.querySelectorAll(sel) ?? []) as any[]) {
            if (seen.has(el)) continue;
            seen.add(el);
            const r = el.getBoundingClientRect?.();
            if (r && (r.width === 0 || r.height === 0)) continue;
            visible.push(el);
          }
        }
        visible[index]?.click();
      }, { sels: selectors, index }).catch(() => { /* the next read decides */ });
    },
    // Every visible button that mentions the mic, audio or mute — wider than the selectors, so a
    // relabelled toggle still shows up in the log.
    describe: async () => (await meetingFrame(page, inv)).evaluate(() => {
      const doc = (globalThis as any).document;
      return (Array.from(doc?.querySelectorAll('button,[role="button"]') ?? []) as any[])
        .filter((el) => { const r = el.getBoundingClientRect?.(); return !r || (r.width > 0 && r.height > 0); })
        .map((el) => String(el.getAttribute('aria-label') || el.getAttribute('data-tooltip') || '').slice(0, 80))
        .filter((l) => /mic|audio|mute/i.test(l))
        .slice(0, 10);
    }).catch(() => [] as string[]),
  };

  return createSpeakQueue({
    enabled: !!inv.voiceAgentEnabled,
    platform: inv.platform,
    mic,
    tts: createTtsPlayback((m) => console.log(`[bot] ${m}`)),
  });
}

/**
 * The CHAT-SEND path — write a line into the meeting chat (acts.v1 `chat_send`).  // L4 (VM).
 *
 * google_meet sends with TRUSTED input: the page-side prepareGmeetChatSend opens the panel, finds the
 * visible composer and its send button by structure (language-independent, never a hidden field or
 * reCAPTCHA's — see chat/reader.ts) and marks them; Playwright then fills the marked composer and
 * clicks the marked button, or presses Enter when the row has no identifiable button. When that path
 * cannot run (no Playwright locator, or a step throws before the line went out), the page-side
 * sendGmeetChatMessage (DOM value + click / synthetic Enter) is the fallback. Either way the send
 * counts only when the line shows in Meet's message list (awaitGmeetChatLanded). jitsi calls the
 * conference's own sendTextMessage (sendJitsiChatMessage). Not gated on voiceAgentEnabled: chat is a
 * text act, not a voice one. Every other platform reports `unsupported_platform`.
 *
 * The outcome is logged here (`chat_send: sent …` once the line is in the meeting, else
 * `chat_send_failed reason=<ChatSendFailure>`) and returned; the act handler (act-dispatch.ts) reports
 * it to meeting-api when the act carried an `id`.
 */
export type ChatSendFailure =
  | 'unsupported_platform'  // the platform's bot has no chat sender
  | 'no_composer'           // no visible chat composer, even after opening the panel
  | 'not_landed'            // written and sent, but the line never showed in the message list
  | 'no_chat_api'           // the page has no sender (bundle missing / jitsi conference API absent)
  | 'page_error'            // the page-side sender threw
  | 'empty_text';

/** The outcome of one chat_send: sent only once the line is in the meeting. */
export type ChatSendResult = { sent: true; via: string } | { sent: false; reason: ChatSendFailure };

export interface ChatSender {
  /** Send `text` into the meeting chat. Resolves `sent: true` only once the line is in the meeting. */
  send(text: string): Promise<ChatSendResult>;
}

/** How long a sent line may take to show in Meet's message list before the send is a failure. */
const GMEET_CHAT_LAND_WAIT_MS = Number(process.env.VEXA_GMEET_CHAT_LAND_WAIT_MS || 8000);

/** google_meet's trusted send: page-side lookup + marks, then Playwright input on the marks, then the
 *  landing check. Resolves the outcome, or null when the trusted path could not put the line out (the
 *  caller falls back to the page-side sender). */
async function sendGmeetTrusted(page: Page, text: string, landWaitMs: number): Promise<ChatSendResult | null> {
  if (typeof (page as { locator?: unknown }).locator !== 'function') return null;
  let found: { composer: string | null; send: string | null; before: number } | null = null;
  const landed = () => page.evaluate(async ({ text, before, waitMs }) => {
    const u = (globalThis as any).VexaBrowserUtils;
    return u?.awaitGmeetChatLanded ? !!(await u.awaitGmeetChatLanded(text, before, waitMs)) : false;
  }, { text, before: found?.before ?? 0, waitMs: landWaitMs });
  try {
    found = await page.evaluate(async (text: string) => {
      const u = (globalThis as any).VexaBrowserUtils;
      if (!u?.prepareGmeetChatSend) return null;
      const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
      return await u.prepareGmeetChatSend(text, { log }) as { composer: string | null; send: string | null; before: number };
    }, text);
    if (!found) return null;
    if (!found.composer) return { sent: false, reason: 'no_composer' };
    const composer = page.locator('[data-vexa-chat-composer]').first();
    await composer.fill(text, { timeout: 5000 });
    const send = page.locator('[data-vexa-chat-send]').first();
    let how: string;
    if (found.send && await send.isEnabled({ timeout: 2000 }).catch(() => false)) {
      await send.click({ timeout: 5000 });
      how = `trusted fill + click (composer via ${found.composer}, send via ${found.send})`;
    } else {
      await composer.press('Enter', { timeout: 5000 });
      how = `trusted fill + Enter (composer via ${found.composer}, send via ${found.send ?? 'none'})`;
    }
    if (await landed()) return { sent: true, via: how };
    console.error(`[bot] chat_send: ${how} — the line did not show in the message list within ${landWaitMs} ms`);
    return { sent: false, reason: 'not_landed' };
  } catch (e) {
    // A step threw. If the line is in the list anyway it went out; otherwise the page-side sender retries.
    if (found?.composer && await landed().catch(() => false)) return { sent: true, via: 'trusted (a step threw after the line went out)' };
    console.error(`[bot] chat_send: trusted path failed, falling back to the page-side sender: ${String(e)}`);
    return null;
  }
}

export function createChatSender(page: Page, inv: Invocation, opts: { landWaitMs?: number } = {}): ChatSender {
  const platform = inv.platform;
  const landWaitMs = opts.landWaitMs ?? GMEET_CHAT_LAND_WAIT_MS;
  const report = (text: string, r: ChatSendResult): ChatSendResult => {
    if (r.sent) console.log(`[bot] chat_send: sent via ${r.via}: "${text.slice(0, 60)}"`);
    else console.error(`[bot] chat_send_failed reason=${r.reason} platform=${platform} chars=${text.length}`);
    return r;
  };
  return {
    async send(text: string): Promise<ChatSendResult> {
      if (platform !== 'google_meet' && platform !== 'jitsi') return report(text, { sent: false, reason: 'unsupported_platform' });
      const trusted = platform === 'google_meet' ? await sendGmeetTrusted(page, text, landWaitMs) : null;
      if (trusted) return report(text, trusted);
      // Runs IN THE BROWSER; the platform's sender lives on the injected bundle.
      const r = await (await meetingFrame(page, inv)).evaluate(async ({ text, platform, landWaitMs }): Promise<ChatSendResult> => {
        const u = (globalThis as any).VexaBrowserUtils;
        const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
        if (platform === 'google_meet') {
          if (!u?.sendGmeetChatMessage) return { sent: false, reason: 'no_chat_api' };
          const res = await u.sendGmeetChatMessage(text, { log, landWaitMs });
          return res.ok ? { sent: true, via: `page-side ${res.send} (composer via ${res.composer})` } : { sent: false, reason: res.reason };
        }
        return u?.sendJitsiChatMessage && u.sendJitsiChatMessage(text)
          ? { sent: true, via: 'jitsi conference API' } : { sent: false, reason: 'no_chat_api' };
      }, { text, platform, landWaitMs }).catch((e): ChatSendResult => {
        console.error(`[bot] chat_send: page-side send threw: ${String(e)}`);
        return { sent: false, reason: 'page_error' };
      });
      return report(text, r);
    },
  };
}
