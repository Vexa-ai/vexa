/**
 * Connects the meeting page's capture to the transcription lane.
 *
 * What the page sends goes to a sink in a file of its own (frame-intake, frame-taps, speaker-hints, transport-edges,
 * observations, teams-captions), so that each is proven without a page. What runs inside the page is in page/. Frames
 * cross as plain numbers over `exposeFunction`: the capture code itself is the page's script, and the bot imports none of it.
 */
import type { Page } from '@vexa/remote-browser';
import { askFrame, framesOf, talkTileNameSelector, talkTileSelector } from '@vexa/join';
import { normalizeNameForIdentity } from '@vexa/mixed-pipeline';
import { isMixedLanePlatform, isPerTrackLanePlatform, readsChatFirst, type Invocation } from '../config/index.js';
import type { BotPipeline } from '../transcription/index.js';
import type { ParticipantObserver } from '../orchestrator/retained-context.js';
import type { ChatLineFacts } from '../orchestrator/chat-consent.js';
import type { TelemetrySink } from '../orchestrator/ports.js';
import type { RemoteAudioActivityTap, RosterScan } from '../orchestrator/aloneness/index.js';
import type { RefusalGate } from '../refusal/gate.js';
import { createFrameIntake } from './frame-intake.js';
import { makeRemoteAudioEnergyTap, makeTelemetryTap } from './frame-taps.js';
import { makeSpeakerHintSink } from './speaker-hints.js';
import { CSRC_RESOLVED_INACTIVE_MS, makeCsrcSink } from './transport-edges.js';
import { makeObservationSink } from './observations.js';
import { makeTeamsCaptionSink } from './teams-captions.js';
import { TEAMS_ENABLE_CAPTIONS, runTeamsCaptionEnable } from './teams-caption-enable.js';
import { meetingFrame } from './meeting-frame.js';
import { startEmbeddedChatReader } from './gmeet-embedded-chat.js';
import { startPerChannelCapture } from './page/per-channel.js';
import { startPerTrackCapture } from './page/per-track.js';
import { requestMixedCaptureRestart, startMixedCapture } from './page/mixed.js';
import { startTransportSensor } from './page/transport-sensor.js';
import { startTeamsSignals } from './page/teams-signals.js';
import { startJitsiSignals } from './page/jitsi-signals.js';
import { startRosterWatch } from './page/roster-watch.js';
import { startTeamsChat } from './page/teams-chat.js';
import { startZoomChat } from './page/zoom-chat.js';
import { stopPageCapture } from './page/stop.js';

/** The longest a stopped capture still takes sound from its page. */
const PAGE_STOP_LIMIT_MS = 5_000;

/** Where the chat's lines go. */
export interface ChatSink {
  /** Each line, with what the reader knows of it. The composition root publishes it as a transcript.v1 `source:'chat'` segment. */
  onLine?: (sender: string, text: string, facts?: ChatLineFacts) => void;
  /** The reader's first look, with how many lines stood there. */
  onFirstLook?: (lines: number) => void;
  /** From when a line counts as written after the bot was let in, in epoch milliseconds, for a reader that judges it itself. */
  readonly countsFrom?: number;
  /** The page shows a field to write in and no list of lines. Resolves whether the bot posted a line, which may bring one. */
  noList?: () => Promise<boolean>;
  /** The chat had to be readable first, was, and no longer is. */
  lost?: () => void;
}

/**
 * Wire the page's capture to the lane: expose the functions the page calls, start the page capture of the platform's
 * lane, and return the function that stops it. When the chat has to be readable first (`readsChatFirst`), its reader is
 * started before anything else, and this throws when it cannot read.
 */
export async function startCaptureBridge(
  page: Page,
  inv: Invocation,
  pipeline: BotPipeline,
  /** Decides which sound may go on. Whoever else wants sound reads it from here (refusal/README.md). */
  gate: RefusalGate,
  telemetry?: TelemetrySink,
  /** What the meeting's chat reader sees (google_meet, jitsi, and teams and zoom when they have stop words or leave-out words). */
  chat: ChatSink = {},
  /** Active-phase silence signal. It remains unavailable until page capture reports ready. */
  activity?: RemoteAudioActivityTap,
  /** Who is in the room and who the platform shows speaking, for the meeting record. */
  participants?: ParticipantObserver,
  /** Hears every typed observation of the page, beside the tape. */
  onPageObservation?: (source: string, observation: unknown) => void,
  /** Hears each joining a Google Meet page shows, and when it cannot tell. The page looks only when this is given. */
  onPeople?: (seen: { arrivals: number; readable: boolean }) => void,
): Promise<() => Promise<void>> {
  const mixed = isMixedLanePlatform(inv.platform);
  const useMix = mixed && !isPerTrackLanePlatform(inv.platform);   // Zoom and Nextcloud Talk: per-track, through the per-channel lane
  const lane: 'gmeet' | 'mixed' = mixed ? 'mixed' : 'gmeet';
  const target = await meetingFrame(page, inv);

  // Every frame passes the gate before the tape (captured-signal.v1, for replay), the lane or any other copy.
  const { onPerSpeakerAudio, onNamedAudio, stop: stopIntake } = createFrameIntake({
    gate, pipeline, useMix, observe: makeRemoteAudioEnergyTap(activity), tape: makeTelemetryTap(lane, telemetry),
  });
  // Names, captions and speaking times are no sound, but they too say who said what: they end with the gate. While it
  // waits only names pass, as the page reports some of them only once; what was said, and when somebody spoke, does not.
  const untilClosed = <A extends unknown[]>(sink: (...args: A) => void) => (...args: A): void => {
    if (gate.state !== 'closed') sink(...args);
  };
  const whileOpen = <A extends unknown[]>(sink: (...args: A) => void) => (...args: A): void => {
    if (gate.state === 'open') sink(...args);
  };
  // mixed lane "who is lit" hint (Zoom/Teams active-speaker → the namer's time window).
  // Epoch-clock-guarded + counted; see makeSpeakerHintSink for the clock contract.
  const otherSpeaking = (name: string, isEnd?: boolean): void => {
    // Teams adds to a guest's name ("Name (Unverified)", "Name 2"): the bot is its own name, so decorated.
    const bot = normalizeNameForIdentity(inv.botName ?? '');
    const own = bot !== '' && normalizeNameForIdentity(name) === bot;
    if (!isEnd && !own) activity?.observeSpeakingMark?.();
    if (inv.platform === 'teams' && !isEnd && !own) activity?.observeOtherSpeaking?.();
  };
  const { sink: onSpeakerHint, crossed: hintsBridgeCrossed } = makeSpeakerHintSink(
    pipeline, undefined, telemetry,
    (name, tMs, isEnd) => {
      if (gate.state === 'open') participants?.speaking(name, tMs, isEnd);
      otherSpeaking(name, isEnd);
    },
  );
  // Before the meeting is told, and for a person left out, a hint says only that somebody else is there: the tape and
  // the lane get none of it.
  const onHint = (name: string, tMs?: number, isEnd?: boolean): void => {
    if (gate.state === 'open' && !gate.isOut({ name })) onSpeakerHint(name, tMs, isEnd);
    else otherSpeaking(name, isEnd);
  };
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
  // The same for a transport edge: before the meeting is told, it tells only the aloneness watch that a source sounds.
  const { sink: onCsrcUntold } = makeCsrcSink(undefined, undefined, undefined, activity);
  const onEdge: typeof onCsrc = (...edge) => (gate.state === 'open' ? onCsrc : onCsrcUntold)(...edge);
  // Every typed observation the capture path produces, teed to the fixture instead of dying with
  // the pod. Page-side producers call __vexaObservation alongside their existing log line; the
  // Node-side ones (the caption-enable outcome) call this sink directly.
  const { sink: observe, crossed: obsBridgeCrossed } = makeObservationSink(
    lane, telemetry, undefined,
    mixed ? (name, tMs) => pipeline.recordRosterName?.(name, tMs) : undefined,
    mixed ? (named, participants, tMs) => pipeline.recordRosterCoverage?.(named, participants, tMs) : undefined,
  );
  const onObservation = untilClosed(observe);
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
  await page.exposeFunction('__vexaSpeakerHint', untilClosed(onHint)).catch(() => { /* optional */ });
  // The meeting record's observations: who the page shows in the room (every platform), and gmeet's tile
  // glow. Neither reaches the pipeline, so what is recorded never changes how a voice is named.
  await page.exposeFunction('__vexaParticipantSeen', untilClosed((name: string): void => {
    if (!gate.isOut({ name })) participants?.seen(name, Date.now());
  })).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaParticipantSpeaking', (name: string, isEnd: boolean): void => {
    if (gate.state !== 'closed' && isEnd !== true) activity?.observeSpeakingMark?.();
    if (gate.state === 'open' && !gate.isOut({ name })) participants?.speaking(name, Date.now(), isEnd === true);
  }).catch(() => { /* optional */ });
  // gmeet and zoom: who is on the page and who of them is shown speaking, at every scan. The gate reads it to leave one
  // person out.
  await page.exposeFunction('__vexaLit', (lit: string[], unnamed: number, tiles: string[], tMs: number): void => {
    gate.shown({ lit, unnamed, tiles, tMs });
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaTracksRestarted', (): void => gate.captureRestarted()).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaTeamsCaption', whileOpen(onTeamsCaption)).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaCsrc', untilClosed(onEdge)).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaObservation', untilClosed((source: string, observation: unknown, tMs?: number): void => {
    observe(source, observation, tMs);
    try { onPageObservation?.(source, observation); } catch { /* never breaks capture */ }
  })).catch(() => { /* optional */ });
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
  // The page's head count, once per scan (Teams' roster, Google Meet's tiles). Optional like stream
  // presence: a lane with no count never calls it, and its aloneness decision then rests on audio alone.
  await page.exposeFunction('__vexaRosterScan', (scan: RosterScan): void => activity?.observeRosterScan?.(scan)).catch((e: Error) => {
    if (!String(e.message).includes('already registered')) throw e;
  });
  // In-meeting chat (google_meet, jitsi, teams and zoom readers) → the embedder's sink (a transcript.v1 `chat`
  // segment at the composition root).
  await page.exposeFunction('__vexaChatMessage', (sender: string, text: string, facts?: ChatLineFacts): void => {
    try { chat.onLine?.(sender, text, facts); } catch (e) { console.error(`[bot] chat sink rejected: ${String(e)}`); }
  }).catch(() => { /* optional */ });
  await page.exposeFunction('__vexaChatLooked', (lines: number): void => chat.onFirstLook?.(lines)).catch(() => { /* optional */ });

  if (onPeople) {
    await page.exposeFunction('__vexaPeople', (arrivals: number, readable: boolean): void => onPeople({ arrivals, readable: readable === true }))
      .catch(() => { /* already registered */ });
  }

  const chatFirst = readsChatFirst(inv);
  if (chatFirst) {
    await page.exposeFunction('__vexaChatLost', (): void => chat.lost?.()).catch(() => { /* the reader then refuses to start */ });
    await page.exposeFunction('__vexaChatNoList', async (): Promise<boolean> => await chat.noList?.() ?? false).catch(() => { /* optional */ });
    // The readers of Teams and Zoom are the ones that say whether they can read.
    const readable = inv.platform === 'zoom' ? await target.evaluate(startZoomChat)
      : inv.platform === 'teams' && await target.evaluate(startTeamsChat, { selfName: inv.botName, admittedAt: chat.countsFrom });
    if (!readable) {
      await target.evaluate(stopPageCapture).catch(() => { /* page already gone */ });
      throw new Error('the meeting chat cannot be read');
    }
  }
  await startPageCapture(target, inv, !!participants, !!onPeople).catch((e) => {
    console.error(`[bot] capture bridge: page-side start failed: ${String(e)}`);
    if (gate.state === 'waiting' && !chatFirst) throw e;   // no chat reader: nobody could say no
  });
  // Google Meet with continuous chat keeps its chat in a Google Chat frame: read it from the bot side. Until that frame
  // shows, this does nothing and the page-side reader (classic panel) does the work.
  const stopEmbeddedChat = inv.platform === 'google_meet'
    ? startEmbeddedChatReader(page, {
      onLine: (sender, text, facts) => { try { chat.onLine?.(sender, text, facts); } catch (e) { console.error(`[bot] chat sink rejected: ${String(e)}`); } },
      onFirstLook: (lines) => chat.onFirstLook?.(lines),
    }, async () => {
      // The page-side reader would keep clicking the toggle and close the panel: stop its timers.
      await target.evaluate(() => { (globalThis as any).__vexaGmeetChat?.destroy?.(); });
    }, (m) => console.log(`[bot] ${m}`))
    : () => { /* not Google Meet */ };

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
    stopEmbeddedChat();
    activity?.unavailable();
    // What the page still sends while it stops is taken. A page that no longer answers is not read for longer than this.
    const late = setTimeout(stopIntake, PAGE_STOP_LIMIT_MS);
    late.unref?.();
    await target.evaluate(stopPageCapture).catch(() => { /* page already gone */ });
    clearTimeout(late);
    stopIntake();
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
async function startPageCapture(target: Page, inv: Invocation, keepRoster: boolean, watchPeople: boolean): Promise<void> {
  const { platform, botName } = inv;
  const isTeams = platform === 'teams', isZoom = platform === 'zoom', isJitsi = platform === 'jitsi';
  if (!isMixedLanePlatform(platform)) {
    await target.evaluate(startPerChannelCapture, { botName, watchPeople, tellLit: !!inv.chatLeaveOutWords?.length });
    return;
  }
  if (isPerTrackLanePlatform(platform)) {
    await target.evaluate(startPerTrackCapture, {
      isTeams, isZoom, botName, tellLit: isZoom && !!inv.chatLeaveOutWords?.length,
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
