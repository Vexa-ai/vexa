/**
 * The seam for a meeting backend that is not a page: it joins and captures by itself, and everything
 * after that is the bot's own: the same orchestrator and lifecycle events, the same per-channel
 * lane, STT and transcript sink, the same stop.
 *
 * No stock entry supplies one. A worker entry hands `main` a factory; without it, or when the
 * factory declines an invocation, the bot takes the browser path.
 */
import { createLivePipeline, serr } from '../transcription/index.js';
import type { Invocation } from '../config/index.js';
import type { ActControllers } from '../orchestrator/act-dispatch.js';
import type { RemoteAudioActivityTap } from '../orchestrator/aloneness/index.js';
import type { BotPipeline } from '../transcription/index.js';
import type { JoinDriver, Pipeline } from '../orchestrator/ports.js';
import { createRefusalGate, type RefusalGate } from '../refusal/gate.js';

/** What a backend's capture reports to the bot. */
export interface BackendCapture {
  /** One participant's audio: its stable channel, display name, mono 16 kHz PCM, start (epoch ms). */
  audio(channel: number, name: string | undefined, pcm: Float32Array, tsMs: number): void;
  /** Capture failed for good. `code` is a short machine word, never free text from the platform. */
  fault(code: string): void;
}

export interface MeetingBackend {
  /** Short name for log lines. */
  name: string;
  join: JoinDriver;
  /** The participant identity behind a channel, for `speaker_key`: stable within the meeting. */
  channelKey(channel: number): string;
  /** Start capturing after admission and return the stop. MUST settle promptly: a wait for the host
   *  (a recording permission, say) belongs behind it, since removal is watched only once the
   *  pipeline has started. */
  startCapture(capture: BackendCapture): Promise<() => Promise<void>>;
}

/** A backend for this invocation, or undefined to take the browser path. MUST NOT throw: a missing
 *  runtime or credential is a join failure, reported by the backend's own JoinDriver. */
export type MeetingBackendFactory = (inv: Invocation) => MeetingBackend | undefined;

/** The page capture's own gate: a frame counts as somebody's voice when its peak passes this. */
export const PRESENCE_PEAK = 0.005;

/**
 * Backend capture into the bot's lane. A capture that fails for good keeps the bot seated, like a
 * page capture that breaks: the fault is recorded for the terminal event, no further audio moves the
 * activity tap, and the silence window ends the meeting.
 */
export function createBackendPipeline(deps: {
  backend: MeetingBackend;
  engine: BotPipeline;
  activity: RemoteAudioActivityTap;
  recordFault: (fault: { source: 'capture'; kind: 'capture_fault'; detail: string }) => void;
  /** Decides which sound may go on. Whoever else wants sound reads it from here (refusal/README.md). */
  gate?: RefusalGate;
  log?: (m: string) => void;
}): Pipeline {
  const { backend, engine, activity, gate = createRefusalGate() } = deps;
  const log = deps.log ?? ((m: string) => console.error(m));
  const fault = (code: string): void => {
    log(`[bot] ${backend.name}: capture failed (${code}); the bot stays seated without audio`);
    deps.recordFault({ source: 'capture', kind: 'capture_fault', detail: `${backend.name}: ${code}` });
  };
  gate.onPass(({ channel, name, pcm, tsMs }) => engine.feedAudio(channel, name, pcm, tsMs));
  return createLivePipeline({
    startCapture: async () => {
      activity.ready();
      return backend.startCapture({
        audio(channel, name, pcm, tsMs) {
          let peak = 0;
          for (const sample of pcm) peak = Math.max(peak, Math.abs(sample));
          if (peak <= 1 / 32768) return;      // digital silence: the lane sees the gap, as in a call
          if (peak > PRESENCE_PEAK) activity.observeRemoteEnergy(peak);
          gate.offer({ channel, name, nameSource: 'platform', key: backend.channelKey(channel), pcm, tsMs });
        },
        fault,
      });
    },
    engine,
    onFault: (stage, e) => {
      if (stage === 'capture-start') fault('capture_start_failed');
      else log(`[bot] live-pipeline: ${stage} failed (non-fatal, bot stays seated): ${serr(e)}`);
    },
  });
}

/** Speaking and chat need a page. Without one each act is answered: `not posted` for a chat send that
 *  asked for its outcome, `not_supported` for the rest. `cannot` names what else this bot cannot do. */
export function pagelessControllers(name: string, to: Pick<ActControllers, 'report' | 'answer'>,
  cannot: NonNullable<ActControllers['cannot']> = [],
  log: (m: string) => void = (m) => console.error(m)): ActControllers {
  return {
    speak: {
      async speak() { /* never reached: `cannot` holds it */ },
      async speakAudio() { /* never reached: `cannot` holds it */ },
      async stop() { /* nothing is ever playing */ },
    },
    chat: {
      async send() {
        log(`[bot] ${name}: chat_send ignored, there is no chat here`);
        return { sent: false, reason: 'unsupported_platform' };
      },
    },
    ...to,
    cannot: ['speak', 'speak_audio', ...cannot],
  };
}
