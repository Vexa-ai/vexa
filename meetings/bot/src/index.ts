/**
 * @vexa/bot — the COMPOSITION ROOT (P7 worker entrypoint).
 *
 * The ONLY place wiring happens (Seemann): validate the invocation.v1 config from the env,
 * build the real adapters for every port, hand them to the pure orchestrator, run to a
 * terminal lifecycle.v1 state, and exit. The container boots here, works, emits, and dies.
 *
 * ┌─ INCREMENT 2a wired the LIVE redis/HTTP transports for the data/control plane:
 * │    • LifecycleSink  → HTTP POST to inv.meetingApiCallbackUrl (lifecycle.v1, retry/backoff)  ✅ LIVE
 * │    • TranscriptSink → redis stream + pub/sub (transcript.v1)                                ✅ LIVE
 * │    • ActsSource     → redis pub/sub on actsChannel(meetingId) (acts.v1)                     ✅ LIVE
 * ├─ INCREMENT 2b wires the browser join + capture + recording (THIS file):
 * │    • JoinDriver     → @vexa/join.joinMeeting over a @vexa/remote-browser page               ✅ WIRED (L4)
 * │    • Pipeline       → capture bridge → @vexa/{gmeet,mixed}-pipeline → @vexa/transcribe-whisper ✅ WIRED (L4 capture · L2/L3 lane)
 * │    • RecordingSink  → per-chunk upload to inv.recordingUploadUrl (master assembled server-side) ✅ WIRED (L4 upload · L3 sink)
 * │    • Speak          → acts.v1 `speak`/`speak_stop` → meeting-UI mic + VM TTS chain          ✅ WIRED (L4)
 * └─ The browser/capture/recording-upload/speak legs are BROWSER- or VM-resident → L4-gated
 *    (proven by the VM run, not unit tests). The lane + assembler cores are L2/L3-proven.
 *
 * Robustness: if the browser cannot be launched (e.g. no display in a non-VM context), the
 * composition root falls back to NO browser session and the orchestrator drives to a clean
 * terminal `failed` (join_failure) rather than crashing the root — same disposability as the
 * lazy redis connect.
 */
// FIRST, before any lane: it puts this launch's hot settings where the lanes read them as they load.
import { hotLaunch } from './hot/env.js';
import type { HotValues } from './hot/types.js';
import { createClient } from 'redis';
import { isMixedLanePlatform, loadInvocation, InvocationError, speakerLaneConfig, type Invocation } from './config/config.js';
import type { Act, LifecycleEvent, TranscriptSegment } from './config/contracts.js';
import { createOrchestrator } from './orchestrator/orchestrator.js';
import { createHttpLifecycleSink } from './adapters/lifecycle-http.js';
import { createSignInEvidence, observeLifecycle } from './session/writeback.js';
import { createRedisTranscriptSink, redisClientFrom } from './adapters/transcript-redis.js';
import { createRedisActsSource, redisActsClientFrom } from './adapters/acts-redis.js';
import { createBrowserJoinDriver } from './join/driver.js';
import { loadJoinModule } from './join/loader.js';
import { loadCaptureScript } from './capture/capture-loader.js';
import { confirmHotLaunch, type ConfirmedLaunch, type ConfirmStatus } from './hot/confirm.js';
import { audioReport, watchFirstAudio } from './hot/report.js';
import type { BundleReport } from './hot/signed-bundle.js';
import { createBotPipeline, createLivePipeline, createTranscribe, languageControlFrom, serr, type BotPipeline } from './transcription/bot-pipeline.js';
import { languageActHandler, observationOf, summarize, type LanguageObservation } from './transcription/language.js';
import { createBotRecordingSink } from './recording/chunk-sink.js';
import {
  createCaptureSignalRecorder, startBotLogSidecar, uploadSignalTapes, wrapTranscribeWithTap, wrapTranscriptWithSnapshot,
  type CaptureSignalRecorder,
} from './telemetry/index.js';
import { uploadJoinFailureScreenshot } from './join/screenshot.js';
import { describeGaps, mergeDegraded, transcriptGapsReport } from './transcription/transcript-gaps.js';
import { createSttFaultReporter } from './transcription/stt-faults.js';
import { failureLogsEnabled, launchSecrets, startBotLogRing } from './telemetry/log-ring.js';
import { startVideoRecording, stopBoth, wantsVideoCapture } from './recording/video-recording.js';
import { withNavigationRefusal } from './join/navigation-guard.js';
import { launchBrowser, startCaptureBridge, startRecording, restartMixedCapture, createSpeakController, createChatSender, type BrowserSession } from './capture/bridge.js';
import { createChatConsent, CHAT_STOP_REASON_PREFIX, type ChatConsent } from './orchestrator/chat-consent.js';
import { createActDispatch } from './orchestrator/act-dispatch.js';
import { createBackendPipeline, pagelessControllers, type MeetingBackendFactory } from './wiring/meeting-backend.js';
import { captureFaultLeaveFault, createDeafLaneMonitor, createRemoteAudioActivityTap, deafLaneFault, createSilenceAlonenessSource, resolveAloneSilenceWindowMs } from './orchestrator/aloneness/monitor.js';
import { installSignalHandlers } from './orchestrator/signals.js';
import { createVoiceNoteJoinDriver, createVoiceNotePipeline, createVoiceNoteSource, voiceNoteIdleMs, voiceNoteMaxActiveMs } from './recording/voice-note.js';
import { createRedisAudioStreamReader, redisStreamClientFrom, type LiveRedisStreamClient } from './adapters/voice-note-redis.js';
import { createRetainedContextCollector, retainsParticipants } from './orchestrator/retained-context.js';
import { createSessionEnd } from './adapters/redis-session-end.js';
import { callMaxActiveMs, createCallJoinDriver, createCallPipeline, createCallSource } from './orchestrator/call/index.js';
import { createLiveKitRoom, type LiveKitSdk } from './adapters/livekit-room.js';
import { runBrowserSession } from './session/browser-session.js';
import type {
  ActReport, ChatSendReport,
  JoinDriver,
  Pipeline,
  LifecycleSink,
  TranscriptSink,
  ActsSource,
  RecordingSink,
} from './orchestrator/ports.js';

/** A console-only lifecycle sink — used for self-host (no `meetingApiCallbackUrl`) and as the
 *  pre-config fallback. The live HTTP sink (createHttpLifecycleSink) replaces it when a
 *  callback URL is configured. */
function consoleLifecycleSink(): LifecycleSink {
  return { async emit(e: LifecycleEvent) { console.log(`[bot] lifecycle.v1 ${e.status}${e.completion_reason ? ` (${e.completion_reason})` : ''}${e.failure_stage ? ` @${e.failure_stage}` : ''}`); } };
}

/** A no-op JoinDriver used ONLY when the browser fails to launch — it reports a join failure so
 *  the orchestrator drives to a clean terminal `failed`(join_failure) instead of the root crashing. */
function noBrowserJoinDriver(reason: string): JoinDriver {
  return {
    async join() { console.error(`[bot] no browser session: ${reason}`); return { outcome: 'error', reason: `no browser session: ${reason}` }; },
    onRemoval() { return () => { /* */ }; },
    async leave() { /* */ },
    async withdraw() { /* no browser — nothing to withdraw */ },
  };
}

/** An offline Pipeline used when there is no browser to capture from (browser-launch failure):
 *  it satisfies the port so the orchestrator can teardown cleanly; it never captures. */
function noBrowserPipeline(): Pipeline {
  return { async start() { /* */ }, async stop() { /* */ } };
}

/** The meeting id that keys the redis transcript/acts channels (0.11 control-plane convention:
 *  the numeric `meeting_id`). Falls back to the platform native id / connection id when the
 *  numeric id is absent (e.g. self-host paths), so the channels are always well-formed. */
function meetingChannelId(inv: Invocation): string | number {
  return inv.meeting_id ?? inv.nativeMeetingId ?? inv.connectionId ?? 'session';
}

/**
 * Derive the hard active-phase cap (ms) from invocation.v1 `automaticLeave`.
 *
 *  `orchestrator.run({ maxActiveMs })` is a HARD ceiling on the active phase that resolves to
 *  `completed(max_bot_time_exceeded)` — a backstop so a bot can never live forever (the granular
 *  silence timeout that maps to left_alone is driven by the injected AlonenessSource). This is a
 *  GENEROUS backstop (default 4h, override with BOT_MAX_ACTIVE_MS in ms). We floor it at the largest
 *  configured lifecycle timeout + 60s so it cannot undercut a more specific lifecycle verdict. */
const DEFAULT_MAX_ACTIVE_MS = 4 * 60 * 60 * 1000; // 4 hours
/** Room past the active cap for the engine start and the teardown before the process deadline. */
const PROCESS_DEADLINE_MARGIN_MS = 30 * 60 * 1000;
function deriveMaxActiveMs(inv: Invocation, everyoneLeftMs: number, env: NodeJS.ProcessEnv = process.env): number {
  const al = inv.automaticLeave ?? {};
  const noOneJoined = al.noOneJoinedTimeout ?? 600_000;
  const waitingRoom = al.waitingRoomTimeout ?? 300_000;
  const MARGIN_MS = 60_000; // give the granular timeouts room to fire first
  const floor = Math.max(everyoneLeftMs, noOneJoined, waitingRoom) + MARGIN_MS;
  const override = Number(env.BOT_MAX_ACTIVE_MS);
  const cap = Number.isFinite(override) && override > 0 ? override : DEFAULT_MAX_ACTIVE_MS;
  return Math.max(cap, floor);
}

/**
 * Tee an ActsSource so EVERY act reaches the orchestrator (its single `handle`, which owns `leave`)
 * AND each side handler — in-meeting acts (speak / speak_stop / chat_send — act-dispatch.ts),
 * transcription language (reconfigure) — from ONE underlying subscription. The orchestrator stays
 * the pure core (it never imports the page controllers or the language control); the side paths
 * are wired here at the composition root.
 */
export function teeActs(
  source: ActsSource,
  sides: Record<string, (act: Act) => void | Promise<void>>,
): ActsSource {
  return {
    subscribe(handler) {
      return source.subscribe((act) => {
        void Promise.resolve(handler(act)).catch((e) => console.error(`[bot] acts: orchestrator handler rejected: ${String(e)}`));
        for (const [name, side] of Object.entries(sides)) {
          void Promise.resolve().then(() => side(act)).catch((e) => console.error(`[bot] acts: ${name} handler rejected: ${String(e)}`));
        }
      });
    },
  };
}

/**
 * Probe the SECONDARY control-plane channel (redis) for the reachability gate (#530). A fresh,
 * short-lived connection with a bounded connect timeout and NO reconnection — a single yes/no on
 * whether redis answers a PING. Never throws: any fault resolves to `false` (unreachable). Uses a
 * throwaway client (not the lazy transcript/acts clients) so the probe can't disturb their state.
 */
async function pingRedis(redisUrl: string, timeoutMs = 3000): Promise<boolean> {
  const client = createClient({ url: redisUrl, socket: { connectTimeout: timeoutMs, reconnectStrategy: false } });
  client.on('error', () => { /* swallow — the probe's verdict is the return value, not a throw */ });
  try {
    await client.connect();
    const pong = await client.ping();
    return pong === 'PONG';
  } catch {
    return false;
  } finally {
    await client.disconnect().catch(() => { /* best-effort */ });
  }
}

export interface MainOptions {
  /** Supplied only by a worker entry that brings its own meeting backend (meeting-backend.ts). */
  backend?: MeetingBackendFactory;
}

export async function main(env: NodeJS.ProcessEnv = process.env, options: MainOptions = {}): Promise<number> {
  // ── browser-session mode: a bot-account sign-in or check, not a meeting (browser-session.ts) ──
  if (env.VEXA_BROWSER_SESSION) return runBrowserSession(env);

  // ── validate config (P14: fail fast) ──
  let inv: Invocation;
  try {
    inv = loadInvocation(env);
  } catch (e) {
    if (e instanceof InvocationError) {
      // No valid connection_id to attribute the failure to → emit a best-effort terminal
      // event and exit non-zero. We have no validated callbackUrl yet, so this goes to the
      // console sink. (The live HTTP sink would POST validation_error once a URL is known.)
      console.error(`[bot] FATAL ${e.message}`);
      consoleLifecycleSink().emit({ connection_id: env.VEXA_CONNECTION_ID ?? '', status: 'failed', failure_stage: 'requested', completion_reason: 'validation_error', reason: e.message, exit_code: 1 }).catch(() => {});
      return 1;
    }
    throw e;
  }

  // ── build the LIVE transports → the pure orchestrator ──
  const meetingId = meetingChannelId(inv);

  // The bot's own commentary, kept in memory so a FAILED terminal can carry it out. Started before
  // the transports and the browser, because the lines that explain a failed join come first.
  const logRing = failureLogsEnabled(env)
    ? startBotLogRing({ secrets: launchSecrets(inv) })
    : undefined;

  // lifecycle.v1: HTTP POST to meeting-api when a callback URL is configured; console-only for
  // self-host (no callback). The HTTP sink retries/backs off and never throws out of emit.
  const lifecycleSink: LifecycleSink = inv.meetingApiCallbackUrl
    ? createHttpLifecycleSink({ callbackUrl: inv.meetingApiCallbackUrl, token: inv.token })
    : consoleLifecycleSink();
  // Every status the bot reports also tells whether it got past sign-in (lobby or admission): only
  // then does a signed-in bot write its profile back (session/writeback.ts shouldWriteBack).
  const signIn = createSignInEvidence();
  const observed = observeLifecycle(lifecycleSink, (status) => signIn.observe(status));
  // What this launch actually ran (bot-hot.v1 Report), on every lifecycle.v1 event as `bot_hot`
  // (additive, like infra_fault): meeting-api keeps it at meetings.data.bot_hot_ran, so a variant is
  // judged by the code and values that ran, fallbacks included. No hot configuration: nothing is added.
  // A bot with a hot configuration and a meeting-api to tell also sends its report once more when audio first flows
  // (hot/report.ts watchFirstAudio), and says so on every report (`audio_signal`).
  const audioSignal = hotLaunch.received && !!inv.meetingApiCallbackUrl;
  const hotRan: { settings: HotValues; settings_by_language: Record<string, HotValues>; problems: string[]; join?: BundleReport; capture?: BundleReport; confirm?: ConfirmStatus; audio_signal?: true } = {
    settings: hotLaunch.settings, settings_by_language: hotLaunch.settingsByLanguage, problems: hotLaunch.problems,
    ...(audioSignal ? { audio_signal: true as const } : {}) };
  // When audio first flowed after joining (hot/report.ts), from the capture's activity tap once it exists.
  let joinedAt: number | undefined;
  let firstAudioAt: () => number | undefined = () => undefined;
  // the bot's own `active` event, sent again as it is (its time included) when audio first flows
  let activeEvent: LifecycleEvent | undefined;
  let stopAudioWatch: () => void = () => { /* not started */ };
  const stamp = (e: LifecycleEvent): LifecycleEvent => {
    if (!hotLaunch.received) return e;
    if (e.status === 'active') { joinedAt ??= Date.now(); activeEvent ??= e; }
    else if (joinedAt !== undefined) stopAudioWatch();     // past `active`: a repeated one would come too late
    return { ...e, bot_hot: { ...hotRan, ...audioReport(joinedAt, firstAudioAt(), Date.now()) } } as LifecycleEvent;
  };
  const lifecycle: LifecycleSink = {
    ...observed,
    emit: (e) => observed.emit(stamp(e)),
    ...(observed.emitReachable ? { emitReachable: (e: LifecycleEvent) => observed.emitReachable!(stamp(e)) } : {}),
  };

  // transcript.v1 + acts.v1: redis. Connect LAZILY — constructing the clients does NOT dial
  // redis, so an unreachable broker doesn't crash the composition root; the first publish/
  // subscribe surfaces the error and the orchestrator drives to a clean terminal `failed`.
  // Every client stops reconnecting once the session is over: meeting-api removes this bot's Redis
  // user on the terminal callback, and a client that kept retrying would never let the bot exit.
  const redisSession = createSessionEnd();
  const transcriptClient = redisClientFrom(inv.redisUrl, { session: redisSession });
  const actsClient = redisActsClientFrom(inv.redisUrl, { session: redisSession });
  const liveTranscript = createRedisTranscriptSink({
    client: transcriptClient,
    meetingId,
    nativeMeetingId: inv.nativeMeetingId,
    token: inv.token,
    // Teams is the current blast radius. Its CSRC lanes need the same complete per-speaker pending
    // snapshot the Dashboard already consumes for GMeet-style live rendering. Leave every sibling
    // platform on the existing wire until this is proven on STAGE and deliberately imported back.
    liveEnvelope: inv.platform === 'teams' ? 'speaker-snapshot' : 'segment',
  });
  const liveActs = createRedisActsSource({ client: actsClient, meetingId });

  // Disposability (P7): a termination signal ends the active phase gracefully (leave → flush →
  // terminal callback → exit 0), bounded by the force-exit watchdog in signals.ts. Listened for from
  // before the browser starts: a stop that comes while it does is kept, and ends the run at once.
  let stopAsked = false;
  let stopRun = (_reason: 'stopped'): void => { stopAsked = true; };
  const releaseSignals = installSignalHandlers({ stop: (reason) => stopRun(reason) });

  // ── 2b: launch the browser + wire join / capture / recording / speak (L4-gated). ──
  // Browser-launch failure must NOT crash the root: fall back to the no-browser drivers so the
  // orchestrator still emits a clean terminal failed(join_failure).
  let session: BrowserSession | null = null;
  let join: JoinDriver;
  let pipeline: Pipeline;
  let botPipeline: BotPipeline | null = null;
  let acts: ActsSource = liveActs;
  // A voice note has no page to record from (its audio arrives as frames), so it records nothing here.
  const isVoiceNote = inv.platform === 'voice_note';
  // A call (#1783) is the same: its audio arrives as the room's tracks, not from a page.
  const isCall = inv.platform === 'vexa_call';
  const noBrowser = isVoiceNote || isCall;
  const backend = noBrowser ? undefined : options.backend?.(inv);
  const recording = inv.recordingEnabled && !noBrowser && !backend ? createBotRecordingSink({ inv, log: (m) => console.log(`[bot] ${m}`) }) : undefined;
  // O-TEL-1: persist the raw captured-signal.v1 stream for offline replay. Off ⇒ the tap is a
  // single undefined-check and the capture path is byte-for-byte unchanged. VEXA_CAPTURE_SIGNAL=1
  // enables it without a control plane (the local hot-loop path).
  const signalRecorder: CaptureSignalRecorder | null =
    (inv.captureSignalEnabled ?? env.VEXA_CAPTURE_SIGNAL === '1')
      ? createCaptureSignalRecorder(inv)
      : null;
  if (signalRecorder) console.log(`[bot] capture-signal recording → ${signalRecorder.path}`);
  // The bot's own commentary, teed beside the tape. Started HERE — before the browser launches —
  // because the lines that explain a failed join are the ones emitted before anything else exists.
  const botLog = signalRecorder ? startBotLogSidecar(signalRecorder.botlogPath) : null;
  // The transcript a VIEWER is left with, folded live and written once at teardown. Every consumer
  // performs this fold (upsert by segment id, delete on retract) and nobody stored the result, so
  // "what did this meeting actually say?" could only be answered by re-running it against a redis
  // that no longer exists by then.
  const snapshot = signalRecorder ? wrapTranscriptWithSnapshot<TranscriptSegment, TranscriptSink>(liveTranscript, signalRecorder.transcriptPath) : null;
  const transcript: TranscriptSink = snapshot ?? liveTranscript;
  // Counts STT failures across the meeting so the terminal lifecycle event can carry WHY a
  // transcript is short or empty, instead of leaving it indistinguishable from a silent room.
  const sttFaults = createSttFaultReporter();
  const retainedContext = retainsParticipants(env) ? createRetainedContextCollector({
    selfName: inv.botName,
    source: inv.platform === 'teams' ? 'dom-outline' : 'dom-active',
    oneAtATime: inv.platform === 'zoom',
  }) : undefined;
  const speakerStreamConfig = speakerLaneConfig(inv.platform, env, hotLaunch.envByLanguage);
  const remoteAudioActivity = createRemoteAudioActivityTap();
  firstAudioAt = () => remoteAudioActivity.snapshot().firstRemoteAudioAt;
  if (audioSignal) {
    stopAudioWatch = watchFirstAudio({
      joined: () => activeEvent !== undefined,
      firstAudioAt,
      send: () => { if (activeEvent) void lifecycle.emit(activeEvent).catch(() => { /* best-effort */ }); },
    });
  }
  const aloneSilenceWindowMs = resolveAloneSilenceWindowMs(inv.automaticLeave?.everyoneLeftTimeout, env);
  // #1192: the guard's one repair attempt, resolved late — the aloneness monitor is built before
  // the browser exists, and the restart needs the live page. Unset until the session launches
  // (and after a launch failure), in which case the guard holds for its window and then leaves.
  let restartCapture: (() => void) | undefined;
  const aloneness = createSilenceAlonenessSource({
    activity: remoteAudioActivity,
    windowMs: aloneSilenceWindowMs,
    onCaptureFault: () => restartCapture?.(),
    // A capture-fault that outlives its repair ends the meeting as left_alone; the typed fault on
    // the terminal event is what tells that leave apart from a room that emptied.
    onCaptureFaultLeave: (i) => sttFaults.record(captureFaultLeaveFault(i)),
  });
  console.log(`[bot] aloneness: silence adapter + deaf-capture guard enabled (window_ms=${aloneSilenceWindowMs})`);
  // The deaf-lane guard: audio keeps arriving and no STT round-trip settles. Its incident is a
  // typed fault on the same accumulator the terminal lifecycle event reports, so a lane that went
  // deaf mid-meeting ends `degraded`, never as a clean meeting that just stopped talking.
  const transcribing = inv.transcribeEnabled !== false && !!inv.transcriptionServiceUrl;
  const deafLane = createDeafLaneMonitor({
    activity: remoteAudioActivity,
    onDeaf: (i) => sttFaults.record(deafLaneFault(i, botPipeline?.coverageLine?.())),
  });
  const stopDeafLane = transcribing ? deafLane.start() : () => { /* nothing to guard */ };
  if (speakerStreamConfig) console.log(`[bot] speaker-stream tuning enabled: ${JSON.stringify(speakerStreamConfig)}`);

  // The live transcription-language setting: seeded from the invocation (validated at parse), then
  // replaced field by field by acts.v1 `reconfigure`. Every lane's next STT call reads it.
  const languageControl = languageControlFrom(inv);
  const observeLanguage = (obs: LanguageObservation): void => {
    try {
      signalRecorder?.sink.captureObservation?.({
        type: 'observation', t: Date.now(), source: 'transcription-language',
        lane: isMixedLanePlatform(inv.platform) ? 'mixed' : 'gmeet', observation: { ...obs },
      });
    } catch { /* an observation must never disturb the meeting */ }
  };
  console.log(`[bot] transcription language: ${summarize(languageControl.get())} (invocation)`);
  observeLanguage(observationOf(languageControl.get(), 'invocation'));
  const languageActs = languageActHandler(languageControl, { observe: observeLanguage });
  // What became of a command goes back on the transcript's signed stream.
  const actAnswers = {
    report: (r: ChatSendReport) => liveTranscript.chatSendResult(r),
    answer: (r: ActReport) => liveTranscript.actResult(r),
  };
  if (noBrowser) {
    // A voice note and a call have no page, and their language is set once, at the start.
    acts = teeActs(liveActs, { 'in-meeting': createActDispatch(pagelessControllers(inv.platform, actAnswers, ['reconfigure'])) });
  }

// ── voice note (#1783): no browser, no join. The note's Redis stream is the capture; the lane,
  // STT and the sinks are the meeting bot's own. Stop (the end marker) ends the note `stopped`; a
  // browser that went away without Stop ends it `left_alone` after the idle timeout. ──
  let voiceStreamClient: LiveRedisStreamClient | null = null;
  let endVoiceNote: ((reason: 'stopped' | 'left_alone') => void) | null = null;
  // Chat consent (chat-consent.ts): the notice on admission, the stop on a stop line. Bound to the
  // orchestrator once it exists; until then a stop line is remembered and applied at once.
  let chatConsent: ChatConsent | null = null;
  let stopByChat: ((word: string) => void) | null = null;
  let aloneHook: (() => void) | null = null;
  let callStats: (() => unknown) | null = null;
  if (isVoiceNote && inv.voiceNote) {
    const vn = inv.voiceNote;
    const engine = createBotPipeline(inv, transcript, {
      transcribe: signalRecorder ? wrapTranscribeWithTap(createTranscribe(inv, languageControl), signalRecorder.path) : undefined,
      languageControl,
      config: speakerStreamConfig,
      onError: (e) => { sttFaults.record(e); console.error(`[bot] pipeline fault: ${String(e)}`); },
    });
    botPipeline = engine;
    voiceStreamClient = redisStreamClientFrom(inv.redisUrl, { session: redisSession });
    const source = createVoiceNoteSource({
      reader: createRedisAudioStreamReader({ client: voiceStreamClient, key: vn.audioStream }),
      feed: (pcm, tsMs) => engine.feedAudio(0, vn.speakerName, pcm, tsMs),
      onEnd: () => endVoiceNote?.('stopped'),
      onIdle: () => endVoiceNote?.('left_alone'),
      idleMs: voiceNoteIdleMs(inv),
      log: (m) => console.log(m),
    });
    join = createVoiceNoteJoinDriver();
    const notePipeline = createVoiceNotePipeline({ source, engine });
    // The note's audio stream is read to its end before the lane flushes; its connection is closed
    // right then, before the terminal callback revokes this bot's Redis user. Left open, the revoke
    // dropped it and every reconnect logged "WRONGPASS invalid username-password pair".
    const streamClient = voiceStreamClient;
    pipeline = {
      start: () => notePipeline.start(),
      async stop() { await notePipeline.stop(); await streamClient.quit().catch(() => { /* best-effort */ }); },
    };
    console.log(`[bot] voice note: reading ${vn.audioStream} (cap ${vn.maxDurationSec}s)`);
  } else if (isCall && inv.call) {
    // ── call (#1783): no browser, no admission. The listener joins the LiveKit room hidden and
    // subscribe-only; each participant's microphone track is its own channel, named by the
    // participant, and so is the audio of a screen they share ("<name> (shared screen)"). The room emptying ends the call through the orchestrator's left_alone path. ──
    const c = inv.call;
    const engine = createBotPipeline(inv, transcript, {
      transcribe: signalRecorder ? wrapTranscribeWithTap(createTranscribe(inv), signalRecorder.path) : undefined,
      config: speakerStreamConfig,
      onError: (e) => { sttFaults.record(e); console.error(`[bot] pipeline fault: ${String(e)}`); },
    });
    botPipeline = engine;
    const sdk = (await import('@livekit/rtc-node')) as unknown as LiveKitSdk;
    const source = createCallSource({
      room: createLiveKitRoom({ sdk, url: c.url, token: c.token, log: (m) => console.log(m),
        screenShareAudio: c.screenShareAudio !== false }),
      feed: (channel, name, pcm, tsMs) => engine.feedAudio(channel, name, pcm, tsMs),
      onEmpty: (why) => { console.log(`[bot] call: ${why}`); aloneHook?.(); },
      emptyGraceMs: (c.emptyGraceSec ?? 30) * 1000,
      firstJoinTimeoutMs: (c.firstJoinTimeoutSec ?? 300) * 1000,
      log: (m) => console.log(m),
    });
    callStats = () => source.stats();
    join = createCallJoinDriver();
    pipeline = createCallPipeline({ source, engine });
    console.log(`[bot] call: listening in room ${c.room} (cap ${c.maxDurationSec}s)`);
  } else if (backend) {
    // ── an injected backend: its own join and capture; the lane, STT, sinks and stop are the bot's. ──
    botPipeline = createBotPipeline(inv, transcript, {
      transcribe: deafLane.watch(signalRecorder
        ? wrapTranscribeWithTap(createTranscribe(inv, languageControl), signalRecorder.path)
        : createTranscribe(inv, languageControl)),
      languageControl,
      config: speakerStreamConfig,
      channelKey: (channel) => backend.channelKey(channel),
      onError: (e) => { sttFaults.record(e); console.error(`[bot] pipeline fault: ${String(e)}`); },
    });
    join = backend.join;
    pipeline = createBackendPipeline({
      backend, engine: botPipeline, activity: remoteAudioActivity, recordFault: (f) => sttFaults.record(f),
    });
    acts = teeActs(liveActs, {
      'in-meeting': createActDispatch(pagelessControllers(backend.name, actAnswers)),
      'transcription-language': languageActs,
    });
    console.log(`[bot] meeting backend: ${backend.name}`);
    if (inv.recordingEnabled) console.error(`[bot] ${backend.name}: recording was asked for, and this backend records nothing`);
  } else try {
    // The signed join module and page capture script this launch runs, verified — or the image's own,
    // with the reason. A launch that names a bundle first asks meeting-api what to run now (hot/confirm.ts):
    // only the bundles of its answer run. Fetched while the browser starts. None of it ever throws.
    const confirming: Promise<ConfirmedLaunch> = hotLaunch.join || hotLaunch.capture
      ? confirmHotLaunch(hotLaunch, { callbackUrl: inv.meetingApiCallbackUrl, token: inv.token, connectionId: inv.connectionId })
      : Promise.resolve({ status: 'same', joinPolicy: hotLaunch.joinPolicy });
    void confirming.then((c) => {
      if (hotLaunch.join || hotLaunch.capture) {
        hotRan.confirm = c.status;
        console.log(`[bot-hot] confirm: ${c.status}${c.detail ? ` (${c.detail})` : ''}`);
        if (c.problems?.length) {
          hotRan.problems = [...hotRan.problems, ...c.problems];
          console.log(`[bot-hot] confirm: kept the image's join value for: ${c.problems.join('; ')}`);
        }
      }
    });
    const joining = confirming.then((c) => loadJoinModule(c.join));
    const capturing = confirming.then((c) => loadCaptureScript(c.capture));
    void joining.then((r) => { hotRan.join = r.report; });
    void capturing.then((r) => { hotRan.capture = r.report; });
    session = await launchBrowser(inv, { signInEvidence: signIn.evidence, captureScript: capturing.then((r) => r.script) }); // L4 (VM)
    const joinModule = await joining;
    join = withNavigationRefusal(createBrowserJoinDriver(session.page, inv, Date.now, joinModule.join, (await confirming).joinPolicy), session.navigation);
    botPipeline = createBotPipeline(inv, transcript, {
      // When recording, every STT round-trip is teed to <session>.stt.jsonl (the capture/STT/assembly
      // bisect); every settled one also tells the deaf-lane guard the lane is alive.
      transcribe: deafLane.watch(signalRecorder
        ? wrapTranscribeWithTap(createTranscribe(inv, languageControl), signalRecorder.path)
        : createTranscribe(inv, languageControl)),
      languageControl,
      config: speakerStreamConfig,
      // Every STT fault is counted and carried out on the terminal lifecycle event (see
      // sttFaults). Logging it here as well keeps the raw line for anyone tailing the container.
      onError: (e) => { sttFaults.record(e); console.error(`[bot] pipeline fault: ${String(e)}`); },
      // The lane's own observations — today, WHICH TURN SPINE it is running on and why that
      // changed. A transcript carries no trace of that, so without this line a stored fixture
      // cannot say whether it is scoring the transport anchor or the fallback that replaced it.
      onObservation: (source, obs, tMs) => {
        try {
          signalRecorder?.sink.captureObservation?.({
            type: 'observation', t: tMs ?? Date.now(), source, lane: 'mixed', observation: obs,
          });
        } catch { /* an observation must never disturb the meeting */ }
      },
    });
    // Defer the page-side capture start to pipeline.start(): the orchestrator calls it AFTER
    // admission (orchestrator.ts:125), on the LIVE meeting page — where addInitScript has injected
    // window.VexaBrowserUtils and the participant <audio> elements exist. Starting it at launch ran
    // the page.evaluate on the BLANK pre-navigation page (no VexaBrowserUtils, no audio), and the
    // subsequent goto to the meeting URL destroyed that context — so capture never attached. (L4.)
    const sess = session, bp = botPipeline, rec = recording;
    restartCapture = () => {
      void restartMixedCapture(sess.page)
        .then((requested) => console.log(`[bot] capture restart ${requested ? 'requested' : 'not applicable (no mixed rescan)'}`))
        .catch((e) => console.error(`[bot] capture restart failed: ${String(e)}`));
    };
    // In-meeting chat (google_meet + jitsi readers) → a transcript.v1 `chat` segment: the sender is the
    // speaker, the wall clock is the timing (epoch seconds, like the audio lanes), and
    // `completed` is immediate — a chat line has no draft phase.
    let chatSeq = 0;
    const chatSender = createChatSender(session.page, inv);
    if (inv.chatNotice || inv.chatStopWords?.length) {
      chatConsent = createChatConsent({
        notice: inv.chatNotice,
        stopWords: inv.chatStopWords,
        send: (t) => chatSender.send(t),
        stop: (word) => stopByChat?.(word),
      });
    }
    const consent = chatConsent;
    const publishChat = (sender: string, text: string): void => {
      consent?.onChat(sender, text);
      const nowMs = Date.now();
      void transcript.publish({
        segment_id: `${inv.connectionId ?? 'session'}:chat:${nowMs}:${chatSeq++}`,
        speaker: sender,
        speaker_key: `chat:${sender}`,
        text,
        start: nowMs / 1000,
        end: nowMs / 1000,
        completed: true,
        source: 'chat',
        absolute_start_time: new Date(nowMs).toISOString(),
        absolute_end_time: new Date(nowMs).toISOString(),
      }).catch((e) => console.error(`[bot] chat publish rejected: ${String(e)}`));
    };
    // #593: a post-admission subsystem failure must NEVER self-evict. createLivePipeline wraps the
    // page-side capture + recording attach + the engine start so pipeline.start() ALWAYS RESOLVES;
    // each failure surfaces LOUD via onFault (console with a full-fidelity serr(e)) instead of
    // throwing into the orchestrator's leave-on-fail backstop (which would hang the bot up).
    pipeline = createLivePipeline({
      // on the live meeting page; the chat notice goes out once capture (and so the chat reader) is up
      startCapture: () => startCaptureBridge(sess.page, inv, bp, signalRecorder?.sink, publishChat, remoteAudioActivity, retainedContext)
        .then((r) => { if (consent) void consent.announce(); return r; }),
      startRecording: rec ? async () => {
        const stopAudio = await startRecording(sess.page, inv, rec);          // MediaRecorder → recording.v1
        if (!wantsVideoCapture(inv)) return stopAudio;
        let stopVideo: (() => Promise<void>) | undefined;
        try { stopVideo = startVideoRecording(inv, { log: (m) => console.log(`[bot] ${m}`) }); }
        catch (e) { console.error(`[bot] video: not started (the audio recording goes on): ${serr(e)}`); }
        return () => stopBoth(stopAudio, stopVideo);
      } : undefined,
      engine: bp,
      onFault: (stage, e) => {
        console.error(`[bot] live-pipeline: ${stage} failed (non-fatal, bot stays seated): ${serr(e)}`);
      },
    });
    // Tee acts: `speak`/`speak_stop` reach the SpeakController (gated on voiceAgentEnabled),
    // `chat_send` reaches the ChatSender (ungated: a text act, not a voice one) and its outcome goes
    // back to meeting-api on the signed stream, as does the answer to an act it cannot do, and `reconfigure` reaches the transcription-language
    // control.
    const inMeeting = createActDispatch({
      speak: createSpeakController(session.page, inv),
      chat: chatSender,
      ...actAnswers,
    });
    acts = teeActs(liveActs, { 'in-meeting': inMeeting, 'transcription-language': languageActs });
  } catch (e) {
    console.error(`[bot] browser launch/capture wiring failed — falling back to clean terminal failed: ${String(e)}`);
    join = noBrowserJoinDriver(String(e));
    pipeline = noBrowserPipeline();
    // No lane runs, so a reconfigure only updates a setting nothing reads — still validated and
    // logged, so the act is never silently dropped.
    acts = teeActs(liveActs, {
      'in-meeting': createActDispatch(pagelessControllers(inv.platform, actAnswers)),
      'transcription-language': languageActs,
    });
  }

  // Reachability gate (#530): only meaningful under a control plane (a callback URL is set). When
  // present, the orchestrator makes the first `joining` emit load-bearing and, if the callback is
  // unreachable, probes redis before refusing to join. Self-host (no callback) has no gate.
  const reachability = inv.meetingApiCallbackUrl
    ? { probeSecondary: () => pingRedis(inv.redisUrl) }
    : undefined;

  // A voice note is never "alone" by silence (a pause is not a departure): its only lonely end is the
  // source's idle timeout, which fires the orchestrator's own left_alone path through this hook.
  const voiceAloneness = {
    onAlone(cb: () => void) { aloneHook = cb; return () => { aloneHook = null; }; },
  };
  const orchestrator = createOrchestrator(inv, {
    lifecycle,
    join,
    pipeline,
    acts,
    aloneness: noBrowser ? voiceAloneness : aloneness,
    recording: recording as RecordingSink | undefined,
    reachability,
    // The node this pod runs on (downward API), and the one picture of a failed join, so the
    // platform retry can place the next attempt elsewhere and a human can see what the bot saw.
    nodeName: process.env.VEXA_NODE_NAME || undefined,
    failureScreenshot: () => uploadJoinFailureScreenshot({
      inv,
      capture: join.screenshot ? () => join.screenshot!() : undefined,
    }),
    // What degraded the meeting, on the terminal event: the STT faults AND every stretch of audio a
    // lane will never transcribe (prod-cutover R4: a loss is a recorded gap, never silent).
    logTail: () => logRing?.tail(),
    degraded: () => {
      const ranges = botPipeline?.missingRanges?.() ?? [];
      const line = describeGaps(ranges);
      if (line) console.error(line);
      return mergeDegraded(sttFaults.report(), transcriptGapsReport(ranges));
    },
    retainedContext: () => retainedContext?.report(),
  });

  // The word in the meeting's chat that asks the bot to leave ends the session like a stop does.
  stopByChat = (word) => orchestrator.stop('stopped', `${CHAT_STOP_REASON_PREFIX}${word}`);
  if (chatConsent?.stoppedBy) stopByChat(chatConsent.stoppedBy);
  endVoiceNote = (reason) => {
    if (reason === 'left_alone') aloneHook?.();
    else orchestrator.stop('stopped');
  };
  session?.page.on('crash', () => {
    console.error('[bot] the meeting page crashed');
    orchestrator.crash('the meeting page crashed (the browser tab died, usually out of memory)');
  });
  stopRun = (reason) => orchestrator.stop(reason);
  if (stopAsked) orchestrator.stop('stopped');
  try {
    const maxActiveMs = isVoiceNote ? voiceNoteMaxActiveMs(inv)
      : isCall ? callMaxActiveMs(inv) : deriveMaxActiveMs(inv, aloneSilenceWindowMs, env);
    // Process deadline, armed when the session turns active: the capped active phase and the teardown
    // together never outlive the cap plus a margin. Past it the worker exits 1, whatever await is
    // still pending, and the control plane reaps the session on the worker's exit. The join phase
    // keeps its own admission and lobby timeouts. Unref'd: it never holds the process.
    const onActive = maxActiveMs > 0 ? () => {
      const deadlineMs = maxActiveMs + PROCESS_DEADLINE_MARGIN_MS;
      setTimeout(() => {
        console.error(`[bot] process deadline ${Math.round(deadlineMs / 60_000)} min after active passed — force exit 1`);
        process.exit(1);
      }, deadlineMs).unref();
    } : undefined;
    const result = await orchestrator.run({ maxActiveMs, onActive });
    // Per speaker: frames and seconds of audio the room delivered (the E2E reads this line).
    if (callStats) console.log(`[bot] call: speakers ${JSON.stringify(callStats())}`);
    return result.exitCode;
  } finally {
    // The session is over (its terminal callback is sent): a Redis auth failure from here on is
    // the revoked credential, and ends the client instead of looping (adapters/redis-session-end.ts).
    redisSession.end();
    stopDeafLane();
    // Tear down the pipeline (capture bridge + recording + engine) + browser (best-effort — a
    // teardown failure must not change the exit code). The orchestrator already stopped the pipeline
    // on a normal end; createLivePipeline.stop() is idempotent, and this also covers an early-exit
    // path that skipped the orchestrator's teardown. (#593)
    await pipeline.stop().catch(() => { /* best-effort */ });
    await signalRecorder?.close().catch(() => { /* best-effort */ });
    // The two teardown sidecars, written BEFORE the upload reads the directory. Both are
    // best-effort by construction: a diagnostic that can change how a meeting ended is worse than
    // no diagnostic. The log tap is released first so the snapshot's own line lands in the file.
    await snapshot?.writeSnapshot().catch(() => { /* best-effort */ });
    botLog?.stop();
    logRing?.stop();   // last of the two taps: each wraps the method it found, so restore is LIFO
    // O-TEL-1: ship the tape AFTER close() (the file is flushed and finalized there) and BEFORE the
    // process exits, because the container's disk dies with it. Best-effort by construction —
    // uploadSignalTapes never throws and never rejects, so nothing here can revise the exit code the
    // orchestrator already returned. Runs inside the 30s SIGTERM grace: one attempt, streamed, with
    // its own timeout, so a slow object store cannot ride the grace all the way to a SIGKILL.
    await uploadSignalTapes(signalRecorder, { inv });
    if (session) await session.close().catch(() => { /* best-effort */ });
    // Quit the redis connections on teardown (best-effort — a quit failure must not change the
    // exit code; they may never have connected if redis was unreachable).
    await transcriptClient.quit().catch(() => { /* best-effort */ });
    await actsClient.quit().catch(() => { /* best-effort */ });
    await voiceStreamClient?.quit().catch(() => { /* best-effort */ });
    // Last: a signal that arrives while the tape uploads or the browser closes must not end the process.
    releaseSignals();
  }
}

// Worker entrypoint: boot, work, emit, die (P7).
if (import.meta.url === `file://${process.argv[1]}`) {
  main().then((code) => process.exit(code)).catch((e) => { console.error(e); process.exit(1); });
}
