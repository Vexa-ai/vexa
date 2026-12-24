/**
 * A meeting joined through a browser page: launch the browser, load the join module and the capture script, and
 * connect join, capture, transcription, recording and the in-meeting commands.
 *
 * A browser that cannot start does not crash the bot: the session falls back to stand-ins and the meeting ends in a
 * clean `failed`.
 */
import type { Invocation } from '../config/index.js';
import type { Pipeline } from '../orchestrator/ports.js';
import { deriveMaxActiveMs, teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { createBrowserJoinDriver } from '../join/driver.js';
import { withNavigationRefusal } from '../join/navigation-guard.js';
import {
  createChatSender, createSpeakController, isChatRead, launchBrowser, restartMixedCapture, startCaptureBridge, startRecording,
  type BrowserSession,
} from '../capture/index.js';
import { createLivePipeline, serr, type BotPipeline } from '../transcription/index.js';
import { createBotRecordingSink } from '../recording/chunk-sink.js';
import { startVideoRecording, stopBoth, wantsVideoCapture, type VideoRecording } from '../recording/video-recording.js';
import { createRefusalGate, type RefusalGate } from '../refusal/gate.js';
import { recordingUntilRefused } from '../refusal/after-refusal.js';
import { createParticipantAudio, type ParticipantAudio } from '../participant-audio/index.js';
import { chooseWhatToRun } from './hot-choice.js';
import { pagelessControllers } from './meeting-backend.js';
import { wireMeetingChat, type MeetingChat } from './meeting-chat.js';
import { noBrowserJoinDriver, noBrowserPipeline } from './no-browser.js';
import { engineFor, type SessionParts, type WiredSession } from './session.js';

export async function wireBrowserMeeting(inv: Invocation, env: NodeJS.ProcessEnv, parts: SessionParts): Promise<WiredSession> {
  const { plane, telemetry, health, language } = parts;
  const gate = createRefusalGate({ waiting: inv.chatNoticeFirst === true });
  const recording = inv.recordingEnabled
    ? recordingUntilRefused(createBotRecordingSink({ inv, log: (m) => console.log(`[bot] ${m}`) }), gate) : undefined;
  let session: BrowserSession | null = null;
  let chat: MeetingChat | null = null;
  let participantAudio: ParticipantAudio | undefined;
  let wired: Pick<WiredSession, 'join' | 'pipeline' | 'acts'>;
  try {
    const { signIn } = plane;
    const hot = chooseWhatToRun(inv, parts.hotLaunch, plane.hot.ran);
    session = await launchBrowser(inv, { signInEvidence: signIn.evidence, captureScript: hot.captureScript });
    const page = session.page;
    const join = withNavigationRefusal(
      createBrowserJoinDriver(page, inv, Date.now, await hot.joinModule, await hot.joinPolicy), session.navigation);
    const engine = engineFor(inv, parts, {
      gate,
      watch: (t) => health.deafLane.watch(t),
      // Which turn spine the lane runs on and why that changed: a transcript carries no trace of it.
      onObservation: (source, obs, tMs) => telemetry.observe(source, obs, { lane: 'mixed', tMs }),
    });
    health.setCaptureRepair(() => restartCapture(page));
    const sender = createChatSender(page, inv);
    chat = wireMeetingChat(inv, telemetry.transcript, sender, gate);
    wired = {
      join,
      pipeline: livePipelineFor(inv, page, engine, recording, chat, gate, parts, (feed) => { participantAudio = feed; }),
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
      opened?.page.on('crash', () => {
        console.error('[bot] the meeting page crashed');
        run.crash('the meeting page crashed (the browser tab died, usually out of memory)');
      });
    },
    async close() {
      await participantAudio?.close();
      await opened?.close().catch(() => { /* best-effort */ });
    },
  };
}

/**
 * Capture and recording start with the pipeline, which the orchestrator starts after admission: on the live meeting
 * page. Started at launch they would attach to a blank page that the navigation then destroys. A part that fails to
 * start is logged and the bot stays in the meeting (#593).
 */
function livePipelineFor(
  inv: Invocation,
  page: BrowserSession['page'],
  engine: BotPipeline,
  recording: WiredSession['recording'],
  chat: MeetingChat,
  gate: RefusalGate,
  { telemetry, health }: SessionParts,
  onParticipantAudio: (feed: ParticipantAudio | undefined) => void,
): Pipeline {
  return createLivePipeline({
    // The chat notice goes out once capture, and so the chat reader, is up. When the meeting has to be told first, the
    // gate lets nothing through until then, and the recording below waits for it.
    startCapture: async () => {
      const feed = createParticipantAudio(inv, gate, () => isChatRead(page, inv));
      onParticipantAudio(feed);
      let heard = false;
      try {
        const stop = await startCaptureBridge(page, inv, engine, gate, telemetry.sink, chat.onLine, health.activity, health.retainedContext);
        heard = true;
        // The feed ends first, while the page still reads the chat; the session's close waits for its goodbye.
        return async () => { void feed?.close(); await stop(); };
      } finally { await chat.announce(heard, (seen) => feed?.notice(seen)); }
    },
    startRecording: recording ? async () => {
      if (gate.state !== 'open') return async () => {};
      const stopAudio = await startRecording(page, inv, recording);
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

function restartCapture(page: BrowserSession['page']): void {
  void restartMixedCapture(page)
    .then((requested) => console.log(`[bot] capture restart ${requested ? 'requested' : 'not applicable (no mixed rescan)'}`))
    .catch((e) => console.error(`[bot] capture restart failed: ${String(e)}`));
}
