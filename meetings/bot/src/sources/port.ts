/**
 * What a meeting backend is: something that joins a meeting and hands over its sound without a page. An official source
 * is one; so is what a worker entry gives to `main`. `wiring/meeting-backend.ts` connects one to the bot's lane.
 */
import type { Invocation } from '../config/index.js';
import type { JoinDriver } from '../orchestrator/ports.js';

/**
 * How a source hands over the sound. Every frame carries its true start.
 *
 * | Sound | The lane | Silence |
 * |---|---|---|
 * | `per_person` | every channel is one participant's own sound: the per-channel lane, on every platform | may be left out |
 * | `mix` | everybody in one stream, with hints of who speaks: the mixed lane, on every platform | is sent like any sound, since this lane counts samples. Time that is missing all the same is filled with silence when the next frame comes |
 */
export type SourceSound = 'per_person' | 'mix';

/** Who is behind a channel. A channel stays one person's for the whole meeting. */
export interface Participant {
  channel: number;
  /** The platform's own id of the person: steady within the meeting, and never shown to people. */
  key: string;
  name?: string;
}

/** Sound that never reached us, by capture time (epoch ms). */
export interface SourceGap {
  channel: number;
  fromMs: number;
  toMs: number;
  reason: 'connection_lost' | 'platform_dropped';
}

/** Why a source has nothing more to give. */
export type SourceEnd = 'meeting_ended' | 'permission_withdrawn' | 'app_stopped';

/** What a backend's capture reports to the bot. Only `fault` and the sound must be used: `audio` when each channel is
 *  one person, `mix` when the platform hands over everybody in one stream (`MeetingBackend.sound`). */
export interface BackendCapture {
  /** One participant's audio: its stable channel, display name, mono 16 kHz PCM, start (epoch ms). */
  audio(channel: number, name: string | undefined, pcm: Float32Array, tsMs: number): void;
  /** Everybody's sound in one stream, its silence included: mono 16 kHz PCM and its start (epoch ms). It is nobody's own: the mixed lane
   *  separates the voices, and names one only from `speaking`. */
  mix(pcm: Float32Array, tsMs: number): void;
  /** The platform says that this person speaks now (`tMs`, epoch ms), or has stopped. A hint for the names in a mix, to
   *  be repeated about every 2 s while it holds. Somebody the platform does not name is not told. */
  speaking(name: string, tMs: number, isEnd?: boolean): void;
  /** Capture failed for good. `code` is a short machine word, never free text from the platform. */
  fault(code: string): void;
  /** Who is behind a channel: told before the channel's first frame, and again when the name changes. Frames that
   *  carry no name of their own then take this one. A key told after the first frame is not taken: one person
   *  keeps one `speaker_key`. */
  person(who: Participant): void;
  gap(gap: SourceGap): void;
  /** The source is over: no frame after this call is heard, and the bot ends the meeting. */
  ended(why: SourceEnd): void;
}

export interface MeetingBackend {
  /** Short name for log lines. */
  name: string;
  join: JoinDriver;
  /** Decides the lane and its timing. An official source must say it; a worker entry's backend that does not is
   *  taken as `per_person`. */
  sound?: SourceSound;
  /** The participant identity behind a channel, for `speaker_key`: stable within the meeting. Used for a
   *  channel that `person` has not named. */
  channelKey(channel: number): string;
  /** Start capturing after admission and return the stop. MUST settle promptly: a wait for the host
   *  (a recording permission, say) belongs behind it, since removal is watched only once the
   *  pipeline has started. */
  startCapture(capture: BackendCapture): Promise<() => Promise<void>>;
}

/** A backend for this invocation, or undefined to take the browser path. MUST NOT throw: a missing
 *  runtime or credential is a join failure, reported by the backend's own JoinDriver. */
export type MeetingBackendFactory = (inv: Invocation) => MeetingBackend | undefined;
