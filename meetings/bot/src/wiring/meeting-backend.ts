/**
 * Connects a meeting backend that is not a page (sources/port.ts): it joins and captures by itself, and
 * everything after that is the bot's own: the same orchestrator and lifecycle events, the same lanes,
 * STT and transcript sink, the same stop.
 *
 * Two ways lead here: an invocation that names an official source (sources/), and a worker entry that
 * hands `main` a factory. Without either the bot takes the browser path.
 */
import { createLivePipeline, serr } from '../transcription/index.js';
import type { ActControllers } from '../orchestrator/act-dispatch.js';
import type { RemoteAudioActivityTap } from '../orchestrator/aloneness/index.js';
import type { BotPipeline, MissingRange } from '../transcription/index.js';
import type { JoinDriver, Pipeline } from '../orchestrator/ports.js';
import type { RefusalGate } from '../refusal/gate.js';
import type { MeetingBackend, Participant, SourceEnd } from '../sources/port.js';
import { createMixClock } from './mix-clock.js';

/** The backend's driver for a bot that is stopped before it asks to join: the meeting hears nothing of it. */
export function neverJoins(join: JoinDriver): JoinDriver {
  return { ...join, join: () => new Promise(() => { /* the stop ends it */ }), withdraw: async () => { /* nothing asked */ } };
}

/** The page capture's own gate: a frame counts as somebody's voice when its peak passes this. */
export const PRESENCE_PEAK = 0.005;

/** The channel of the one mix, as in the captured-signal tape. */
const MIX = 999;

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
  gate: RefusalGate;
  /** Who is behind a channel; the backend's own answer when left out. */
  channelKey?: (channel: number) => string;
  /** The participants told so far, by channel. */
  people?: Map<number, Participant>;
  onGap?: (gap: MissingRange) => void;
  onEnded?: (why: SourceEnd) => void;
  log?: (m: string) => void;
}): Pipeline {
  const { backend, engine, activity, gate } = deps;
  const channelKey = deps.channelKey ?? ((channel: number) => backend.channelKey(channel));
  const people = deps.people ?? new Map<number, Participant>();
  const mixed = backend.sound === 'mix';
  let over = false, mismatched = false;
  const log = deps.log ?? ((m: string) => console.error(m));
  const fault = (code: string): void => {
    log(`[bot] ${backend.name}: capture failed (${code}); the bot stays seated without audio`);
    deps.recordFault({ source: 'capture', kind: 'capture_fault', detail: `${backend.name}: ${code}` });
  };
  const feedMix = createMixClock((pcm, tsMs) => engine.feedMixedAudio(pcm, tsMs));
  gate.onPass(({ channel, name, pcm, tsMs }) => {
    if (mixed) feedMix(pcm, tsMs);
    else engine.feedAudio(channel, name, pcm, tsMs);
  });
  /** Takes a frame in and gives its peak, or nothing when the frame is not for the lane. */
  const taken = (pcm: Float32Array, asMix: boolean): number | undefined => {
    if (over) return undefined;
    if (asMix !== mixed) {      // a mix passed off as one person, or the reverse: neither lane may take it
      if (!mismatched) { mismatched = true; fault('sound_not_as_declared'); }
      return undefined;
    }
    let peak = 0;
    for (const sample of pcm) peak = Math.max(peak, Math.abs(sample));
    if (peak > PRESENCE_PEAK) activity.observeRemoteEnergy(peak);
    return peak;
  };
  return createLivePipeline({
    startCapture: async () => {
      activity.ready();
      return backend.startCapture({
        audio(channel, name, pcm, tsMs) {
          // Digital silence stays out: this lane reads every frame's own time and sees the gap, as in a call.
          if ((taken(pcm, false) ?? 0) <= 1 / 32768) return;
          gate.offer({ channel, name: name ?? people.get(channel)?.name, nameSource: 'platform', key: channelKey(channel), pcm, tsMs });
        },
        mix(pcm, tsMs) {
          // Nobody can be cut out of a mix, so it names nobody: only a closed gate stops it.
          if (taken(pcm, true) !== undefined) gate.offer({ channel: MIX, nameSource: 'inferred', pcm, tsMs });
        },
        speaking(name, tMs, isEnd) { if (!over && mixed && name && gate.state === 'open') engine.recordHint(name, tMs, isEnd); },
        fault,
        person(who) { people.set(who.channel, who); },
        gap({ channel, fromMs, toMs, reason }) {
          deps.onGap?.({ speakerName: people.get(channel)?.name ?? '', startMs: fromMs, endMs: toMs, reason });
        },
        ended(why) {
          if (over) return;
          over = true;
          log(`[bot] ${backend.name}: ended (${why})`);
          if (why === 'permission_withdrawn') gate.closeAll(why);     // what was not yet written or sent goes too
          if (why !== 'meeting_ended') deps.recordFault({ source: 'capture', kind: 'capture_fault', detail: `${backend.name}: ${why}` });
          deps.onEnded?.(why);
        },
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
