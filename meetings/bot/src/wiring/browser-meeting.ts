/**
 * A meeting joined through a browser page: launch the browser, load the join module and the capture script, and
 * connect join, capture, transcription, recording and the in-meeting commands.
 *
 * A browser that cannot start does not crash the bot: the session falls back to stand-ins and the meeting ends in a
 * clean `failed`.
 */
import { readsChatFirst, type Invocation } from '../config/index.js';
import type { Page } from '@vexa/remote-browser';
import type { JoinDriver, Pipeline } from '../orchestrator/ports.js';
import { deriveMaxActiveMs, teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { createBrowserJoinDriver } from '../join/driver.js';
import { withNavigationRefusal } from '../join/navigation-guard.js';
import {
  createChatSender, createSpeakController, isChatRead, launchBrowser, restartMixedCapture, startCaptureBridge, startRecording,
  type BrowserSession, type ChatSender,
} from '../capture/index.js';
import { codecSeen, hearingLine, type CodecSeen } from '../capture/teams-hearing.js';
import { freeMemory } from '../join/free-memory.js';
import { SECOND_LOBBY_WAIT_MS, secondEntryWaitMs } from '../join/second-entry.js';
import { imageVersion } from '../telemetry/headers.js';
import { createLivePipeline, serr, type BotPipeline } from '../transcription/index.js';
import { createBotRecordingSink } from '../recording/chunk-sink.js';
import { startVideoRecording, stopBoth, wantsVideoCapture, type VideoRecording } from '../recording/video-recording.js';
import { createRefusalGate, type RefusalGate } from '../refusal/gate.js';
import { createOnePersonFilter } from '../refusal/leave-one-out.js';
import { createTrackPersonFilter } from '../refusal/leave-one-out-tracks.js';
import { describeLeftOut, whenDropped } from '../refusal/person-filter.js';
import { recordingUntilRefused } from '../refusal/after-refusal.js';
import { createParticipantAudio, type MeetingChatAccess, type ParticipantAudio } from '../participant-audio/index.js';
import { chooseWhatToRun } from './hot-choice.js';
import { pagelessControllers } from './meeting-backend.js';
import { chatPerPage, wireMeetingChat, type MeetingChat } from './meeting-chat.js';
import { noBrowserJoinDriver, noBrowserPipeline } from './no-browser.js';
import { createTeamsSeat, type TeamsSeat } from './teams-seat.js';
import { engineFor, type SessionParts, type WiredSession } from './session.js';

export async function wireBrowserMeeting(inv: Invocation, env: NodeJS.ProcessEnv, parts: SessionParts): Promise<WiredSession> {
  const { plane, telemetry, health, language } = parts;
  const gate = createRefusalGate({
    waiting: inv.chatNoticeFirst === true || readsChatFirst(inv),
    stampedWhenFull: inv.platform === 'google_meet',
    onePersonAtATime: inv.chatLeaveOutWords?.length ? {
      filter: inv.platform === 'zoom' ? createTrackPersonFilter : createOnePersonFilter,
      dropped: whenDropped(() => health.deafLane.noteTranscribe()),
    } : undefined,
  });
  telemetry.dropTapeUnlessOpen(gate, !!(inv.chatStopWords?.length || inv.chatLeaveOutWords?.length));
  // A page that stops reporting must not keep sound waiting: the filter hears the time from here too.
  const clock = inv.chatLeaveOutWords?.length ? setInterval(() => {
    try { gate.tick(); } catch (e) { console.error(`[bot] refusal gate: a reader of the sound failed: ${serr(e)}`); }
  }, 1000) : undefined;
  clock?.unref?.();
  const upload = inv.recordingEnabled ? createBotRecordingSink({ inv, log: (m) => console.log(`[bot] ${m}`) }) : undefined;
  let recorded = false;
  // A chunk is kept only while nobody refused and the bot is not moving to its second page.
  const recording = upload && recordingUntilRefused(
    { ...upload, chunk: ((...c) => { if (seat?.moving()) return; recorded = true; upload.chunk(...c); }) as typeof upload.chunk }, gate);
  const codecs: Array<CodecSeen | undefined> = [];
  let seat: TeamsSeat | undefined;
  let session: BrowserSession | null = null;
  let chat: MeetingChat | null = null;
  let participantAudio: ParticipantAudio | undefined;
  let wired: Pick<WiredSession, 'join' | 'pipeline' | 'acts'>;
  try {
    const { signIn } = plane;
    const hot = chooseWhatToRun(inv, parts.hotLaunch, plane.hot.ran);
    session = await launchBrowser(inv, { signInEvidence: signIn.evidence, captureScript: hot.captureScript });
    const { context, navigation } = session;
    const joinModule = await hot.joinModule, joinPolicy = await hot.joinPolicy;
    const driverFor = (page: Page, asked: Invocation) => withNavigationRefusal(
      createBrowserJoinDriver(page, asked, Date.now, joinModule, joinPolicy), navigation);
    const first = driverFor(session.page, inv);
    const waitMs = secondEntryWaitMs(inv, env);
    seat = waitMs === undefined ? undefined : createTeamsSeat({
      waitMs, first: session.page, driver: first,
      openPage: async () => {
        const next = await context.newPage();
        await next.addInitScript('window.__vexaTeamsKeepCodecs = true;');
        return next;
      },
      driverFor: (page) => driverFor(page, withLobbyWait(inv, SECOND_LOBBY_WAIT_MS)),
      snapshot: () => health.activity.snapshot(),
      recorded: () => recorded,
      freeMemory: () => freeMemory(),
    });
    health.setSecondEntry(() => seat?.secondEntry());
    const page = seat?.page ?? session.page;
    const join = seat?.join ?? first;
    const engine = engineFor(inv, parts, {
      gate,
      watch: (t) => health.deafLane.watch(t),
      // Which turn spine the lane runs on and why that changed: a transcript carries no trace of it.
      onObservation: (source, obs, tMs) => telemetry.observe(source, obs, { lane: 'mixed', tMs }),
    });
    health.setCaptureRepair(() => restartCapture(page));
    const sender = createChatSender(page, inv);
    const meetingChat = wireMeetingChat(inv, telemetry.transcript, sender, gate,
      (name) => health.retainedContext?.forget?.(name), (name) => plane.transcript.participantRefused(name));
    chat = meetingChat;
    wired = {
      join: tellWhenLetIn(join, meetingChat.letIn),
      pipeline: livePipelineFor(inv, page, engine, recording, meetingChat, sender, gate, parts, (feed) => { participantAudio = feed; }, codecs, seat),
      acts: teeActs(plane.acts, {
        'in-meeting': createActDispatch({ speak: createSpeakController(page, inv), chat: sender, ...plane.actAnswers }),
        'transcription-language': language.onAct,
      }),
    };
  } catch (e) {
    console.error(`[bot] browser launch/capture wiring failed — falling back to clean terminal failed: ${String(e)}`);
    wired = {
      join: noBrowserJoinDriver(String(e)),
      pipeline: noBrowserPipeline(),
      // No lane runs, but a reconfigure is still checked and logged, never silently dropped.
      acts: teeActs(plane.acts, {
        'in-meeting': createActDispatch(pagelessControllers(inv.platform, plane.actAnswers)),
        'transcription-language': language.onAct,
      }),
    };
  }
  const opened = session;
  return {
    ...wired,
    aloneness: health.aloneness,
    recording,
    maxActiveMs: deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env),
    onReady(run) {
      chat?.onReady(run);
      const crashed = (): void => {
        console.error('[bot] the meeting page crashed');
        run.crash('the meeting page crashed (the browser tab died, usually out of memory)');
      };
      if (seat) seat.onCrash(crashed);
      else opened?.page.on('crash', crashed);
    },
    logStats(result) {
      if (inv.platform === 'teams' && opened) {
        console.log(`[bot] ${hearingLine({
          snapshot: health.activity.snapshot(), reason: result.completionReason, image: imageVersion(),
          pages: codecs, secondEntry: seat?.secondEntry(), mayEnterAgain: !!seat })}`);
      }
      const seconds = gate.leftOut();
      if (seconds) console.log(describeLeftOut(seconds));
      const measured = gate.measured();
      if (measured) console.log(measured);
    },
    async close() {
      clearInterval(clock);
      await participantAudio?.close();
      await opened?.close().catch(() => { /* best-effort */ });
    },
  };
}

/** Calls `letIn` the moment the driver says that the bot is in the meeting. */
function tellWhenLetIn(driver: JoinDriver, letIn: () => void): JoinDriver {
  return {
    ...driver,
    join: (report) => driver.join((status, detail) => {
      if (status === 'active') letIn();
      return report(status, detail);
    }),
  };
}

/**
 * Capture and recording start with the pipeline, which the orchestrator starts after admission: on the live meeting
 * page. Started at launch they would attach to a blank page that the navigation then destroys. A part that fails to
 * start is logged and the bot stays in the meeting (#593).
 */
export function livePipelineFor(
  inv: Invocation,
  page: BrowserSession['page'],
  engine: BotPipeline,
  recording: WiredSession['recording'],
  chat: MeetingChat,
  sender: ChatSender,
  gate: RefusalGate,
  { telemetry, health }: SessionParts,
  onParticipantAudio: (feed: ParticipantAudio | undefined) => void,
  codecs: Array<CodecSeen | undefined>,
  seat?: TeamsSeat,
  /** Makes the live sound feed; its tests give one that dials no address. */
  feedFor: (inv: Invocation, gate: RefusalGate, chat: MeetingChatAccess) => ParticipantAudio | undefined = createParticipantAudio,
): Pipeline {
  let feed: ParticipantAudio | undefined;
  const withChat = chatPerPage(chat, inv);
  const attachCapture = (on: BrowserSession['page']): Promise<() => Promise<void>> => {
    const nth = codecs.push(undefined) - 1;
    // One gate for the whole meeting: a refusal on the first page holds on the second.
    return withChat((sink) => startCaptureBridge(on, inv, engine, gate, telemetry.sink, sink, health.activity, health.retainedContext,
      (source, obs) => { codecs[nth] = codecSeen(source, obs) ?? codecs[nth]; },
      feed && ((seen) => feed?.people(seen))));
  };
  return createLivePipeline({
    // The chat notice goes out once capture, and so the chat reader, is up. When the meeting has to be told first, or
    // its chat has to be readable first, the gate lets nothing through until then, and the recording below waits for it.
    startCapture: async () => {
      feed = feedFor(inv, gate, {
        isRead: () => isChatRead(page, inv),
        postNotice: async () => { const posted = await sender.send(inv.chatNotice!.trim()); return posted.sent && !posted.unseen; },
      });
      onParticipantAudio(feed);
      let heard = false;
      try {
        const stop = await (seat ? seat.startCapture(attachCapture) : attachCapture(page));
        heard = true;
        // The feed ends first, while the page still reads the chat; the session's close waits for its goodbye.
        return async () => { void feed?.close(); await stop(); };
      } finally {
        const announce = (): Promise<void> => chat.announce(heard, (seen) => feed?.notice(seen));
        // Only a meeting that must be told first waits here for the page to say who is there: a recording must not start late.
        const announced = feed && heard ? feed.beforeNotice().then(announce) : announce();
        if (inv.chatNoticeFirst || !feed) await announced;
        else void announced.catch((e) => console.error(`[bot] chat notice: not announced: ${serr(e)}`));
      }
    },
    startRecording: recording ? async () => {
      if (gate.state !== 'open') return async () => {};
      const attach = (on: BrowserSession['page']) => startRecording(on, inv, recording);
      const stopAudio = await (seat ? seat.startRecording(attach) : attach(page));
      // Attaching waits for the first sound: somebody may have said no meanwhile.
      if (!wantsVideoCapture(inv) || gate.state !== 'open') return stopAudio;
      let video: VideoRecording | undefined;
      try { video = startVideoRecording(inv, { log: (m) => console.log(`[bot] ${m}`) }); }
      catch (e) { console.error(`[bot] video: not started (the audio recording goes on): ${serr(e)}`); }
      gate.onRefusal(() => { void video?.discard(); });
      return () => stopBoth(stopAudio, video?.stop);
    } : undefined,
    engine,
    onFault: (stage, e) => {
      console.error(`[bot] live-pipeline: ${stage} failed (non-fatal, bot stays seated): ${serr(e)}`);
    },
  });
}

/** The invocation with a lobby wait of at most `ms`. */
function withLobbyWait(inv: Invocation, ms: number): Invocation {
  const asked = inv.automaticLeave?.waitingRoomTimeout;
  return { ...inv, automaticLeave: { ...inv.automaticLeave, waitingRoomTimeout: Math.min(asked || ms, ms) } } as Invocation;
}

function restartCapture(page: BrowserSession['page']): void {
  void restartMixedCapture(page)
    .then((requested) => console.log(`[bot] capture restart ${requested ? 'requested' : 'not applicable (no mixed rescan)'}`))
    .catch((e) => console.error(`[bot] capture restart failed: ${String(e)}`));
}
