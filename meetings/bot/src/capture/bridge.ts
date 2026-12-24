/**
 * Connects the meeting page's capture to the transcription lane.
 *
 * What the page sends goes to a sink in a file of its own (frame-taps, speaker-hints, transport-edges, observations,
 * teams-captions), so that each is proven without a page. What runs inside the page is in page/. Frames cross as plain
 * numbers over `exposeFunction`: the capture code itself is the page's script, and the bot imports none of it.
 */
import type { Page } from '@vexa/remote-browser';
import { askFrame, framesOf, talkTileNameSelector, talkTileSelector } from '@vexa/join';
import { isMixedLanePlatform, isPerTrackLanePlatform, type Invocation } from '../config/index.js';
import type { BotPipeline } from '../transcription/index.js';
import type { ParticipantObserver } from '../orchestrator/retained-context.js';
import type { TelemetrySink } from '../orchestrator/ports.js';
import type { RemoteAudioActivityTap, RosterScan } from '../orchestrator/aloneness/index.js';
import { makeRemoteAudioEnergyTap, makeTelemetryTap } from './frame-taps.js';
import { makeSpeakerHintSink } from './speaker-hints.js';
import { CSRC_RESOLVED_INACTIVE_MS, makeCsrcSink } from './transport-edges.js';
import { makeObservationSink } from './observations.js';
import { makeTeamsCaptionSink } from './teams-captions.js';
import { TEAMS_ENABLE_CAPTIONS, runTeamsCaptionEnable } from './teams-caption-enable.js';
import { meetingFrame } from './meeting-frame.js';
import { startPerChannelCapture } from './page/per-channel.js';
import { startPerTrackCapture } from './page/per-track.js';
import { requestMixedCaptureRestart, startMixedCapture } from './page/mixed.js';
import { startTransportSensor } from './page/transport-sensor.js';
import { startTeamsSignals } from './page/teams-signals.js';
import { startJitsiSignals } from './page/jitsi-signals.js';
import { startRosterWatch } from './page/roster-watch.js';
import { stopPageCapture } from './page/stop.js';

/**
 * Wire the page's capture to the lane: expose the functions the page calls, start the page capture of the platform's
 * lane, and return the function that stops it.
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
  /** Hears every typed observation of the page, beside the tape. */
  onPageObservation?: (source: string, observation: unknown) => void,
): Promise<() => Promise<void>> {
  const mixed = isMixedLanePlatform(inv.platform);
  const useMix = mixed && !isPerTrackLanePlatform(inv.platform);   // Zoom and Nextcloud Talk: per-track, through the per-channel lane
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
    (name, tMs, isEnd) => {
      participants?.speaking(name, tMs, isEnd);
      // Teams adds to a guest's name ("Name (Unverified)"), so whatever begins with the bot's name counts as the bot.
      const own = name.trim().toLowerCase().startsWith((inv.botName ?? '').trim().toLowerCase());
      if (inv.platform === 'teams' && !isEnd && !own) activity?.observeOtherSpeaking?.();
    },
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
    mixed ? (name, tMs) => pipeline.recordRosterName?.(name, tMs) : undefined,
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
  // The meeting record's observations: who the page shows in the room (every platform), and gmeet's tile
  // glow. Neither reaches the pipeline, so what is recorded never changes how a voice is named.
  await page.exposeFunction('__vexaParticipantSeen', (name: string): void => {
    participants?.seen(name, Date.now());
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaParticipantSpeaking', (name: string, isEnd: boolean): void => {
    participants?.speaking(name, Date.now(), isEnd === true);
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaTeamsCaption', onTeamsCaption).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaCsrc', onCsrc).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaObservation', (source: string, observation: unknown, tMs?: number): void => {
    onObservation(source, observation, tMs);
    try { onPageObservation?.(source, observation); } catch { /* never breaks capture */ }
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaRemoteAudioReady', (): void => activity?.ready()).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  // #1192: how many remote streams the mix is CURRENTLY connected to and receiving from. Frame
  // arrival alone cannot separate an emptied room and a dead capture chain; this is the bit that
  // separates them, and it exists only on the page. Optional by design — the gmeet lane never
  // calls it, so its aloneness behaviour is unchanged.
  await page.exposeFunction('__vexaStreamPresence', (count: number, quiet = false, held?: number): void => {
    activity?.observeStreamPresence?.(count, inv.platform === 'teams' && quiet === true, held);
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

  await startPageCapture(target, inv, !!participants).catch((e) => {
    console.error(`[bot] capture bridge: page-side start failed: ${String(e)}`);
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
    await target.evaluate(stopPageCapture).catch(() => { /* page already gone */ });
  };
}

/**
 * Start the page capture of the platform's lane.
 *
 * Zoom/Teams/Jitsi ride the WebRTC hook (installRemoteAudioHook, installed pre-nav), which mirrors
 * each remote participant's audio track into w.__vexaCapturedRemoteAudioStreams AND into a hidden
 * <audio data-vexa-injected> element (that latter copy is what the recorder taps — untouched by
 * either path below). Two transcription topologies split here:
 *   • PER-TRACK (Zoom — confirmed live: multi-stream, stable per-participant, 0 teardowns): capture
 *     EACH track on its OWN channel and name it from the active-speaker hints, through the SAME
 *     per-channel, name-at-onset engine Google Meet uses. A track = one speaker (ground truth), so
 *     overlap is separated by the tracks themselves.
 *   • MIXED (Teams/Jitsi — per-track topology NOT yet witnessed; Teams may use remapped active-
 *     speaker SLOTS): combine every track into ONE stream and let @vexa/mixed-pipeline (pyannote)
 *     re-separate speakers, named by time-windowed hints. Kept until each platform's streams are
 *     seen live (streams ≈ participants → safe to flip to per-track; streams ≫ participants → slots).
 */
async function startPageCapture(target: Page, inv: Invocation, keepRoster: boolean): Promise<void> {
  const { platform, botName } = inv;
  const isTeams = platform === 'teams', isZoom = platform === 'zoom', isJitsi = platform === 'jitsi';
  if (!isMixedLanePlatform(platform)) {
    await target.evaluate(startPerChannelCapture, { botName });
    return;
  }
  if (isPerTrackLanePlatform(platform)) {
    await target.evaluate(startPerTrackCapture, {
      isTeams, isZoom, botName,
      talkTiles: platform === 'nextcloud_talk' ? { tileSelector: talkTileSelector, nameSelector: talkTileNameSelector } : null,
    });
  } else {
    await target.evaluate(startMixedCapture, {
      isTeams,
      mainAudioGraceMs: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_GRACE_MS || 15000),
      mainAudioSilenceMs: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_SILENCE_MS || 20000),
      mainAudioEnergyRms: Number(process.env.VEXA_TEAMS_MAIN_AUDIO_ENERGY_RMS || 0.006),
    });
    await target.evaluate(startTransportSensor, { csrcInactiveMs: CSRC_RESOLVED_INACTIVE_MS });
    if (isTeams) await target.evaluate(startTeamsSignals, { botName });
    if (isJitsi) await target.evaluate(startJitsiSignals, { botName });
  }
  if (keepRoster && (isZoom || isJitsi)) await target.evaluate(startRosterWatch, { isZoom });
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
