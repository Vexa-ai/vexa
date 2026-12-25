/**
 * The live sound of each participant, sent to the address its owner saved (participant-audio.v1). The folder's one door.
 *
 * It reads the sound the refusal gate lets through and keeps no second capture. Without `participantAudio` in the launch
 * nothing here runs. No sound goes out before the people in the meeting were told and can refuse (told.ts), and none from
 * the moment somebody joins until they were told too (joinings.ts).
 */
import type { Invocation } from '../config/index.js';
import { lengthMs } from '../refusal/frame-time.js';
import type { Frame, RefusalGate } from '../refusal/gate.js';
import { Joinings, type JoiningTimes, type People } from './joinings.js';
import type { Message, SoundOff, SoundState } from './messages.js';
import { Sender, type SenderOptions } from './sender.js';
import { ParticipantStreams } from './streams.js';
import { Told } from './told.js';
import { soundFrame, VERSION } from './wire.js';

/** What the feed needs of the meeting. */
export interface MeetingChatAccess {
  /** Whether the bot reads the chat right now. */
  isRead(): Promise<boolean>;
  /** Post the notice once more; true once it stands in the chat. */
  postNotice(): Promise<boolean>;
}

export interface ParticipantAudio {
  /** The meeting page looked at who is there. */
  people(seen: People): void;
  /** Call before the notice is posted: it tells whoever is in the meeting now. Resolves when the page can say so, at the latest
   *  after five seconds. */
  beforeNotice(): Promise<void>;
  /** Whether the notice was seen in the meeting's chat. Until this is called with true, no sound goes out. */
  notice(seen: boolean): void;
  /** Take no more sound, send what waits, say goodbye. A second call waits for the first. */
  close(): Promise<void>;
}

/** How long the first notice waits for the page to say who is there. */
const PEOPLE_WAIT_MS = 5_000;

/** Where each participant's sound comes apart. Elsewhere the bot hears one mix, and no part of a mix is one person's. */
const SEPARATE = new Set(['google_meet', 'zoom']);
/** Separate too, and switched off: on Zoom the bot does not check, while sound goes out, that it still reads the chat. */
const OFF: ReadonlySet<string> = new Set(['zoom']);

export function createParticipantAudio(
  inv: Invocation,
  gate: RefusalGate,
  chat: MeetingChatAccess,
  overrides: Partial<Pick<SenderOptions, 'dial' | 'resolver' | 'now' | 'retryMs' | 'log'>>
    & { off?: ReadonlySet<string>; askChatEveryMs?: number; joinings?: JoiningTimes; peopleWaitMs?: number } = {},
): ParticipantAudio | undefined {
  const target = inv.participantAudio;
  if (!target) return undefined;
  if (!SEPARATE.has(inv.platform)) {
    console.error(`[bot] participant audio: not sent, ${inv.platform} gives one mixed sound`);
    return undefined;
  }
  if ((overrides.off ?? OFF).has(inv.platform)) {
    console.error(`[bot] participant audio: not sent, on ${inv.platform} the bot does not check that it still reads the chat while sound goes out`);
    return undefined;
  }
  if (!inv.chatNotice?.trim() || !inv.chatStopWords?.length) {
    console.error('[bot] participant audio: not sent, the launch has no notice or no word to refuse with');
    return undefined;
  }
  const now = overrides.now ?? Date.now;
  /** The time of the frame's first sample. The Google Meet page stamps a frame when it is full, the Zoom page when it began. */
  const began = ({ tsMs, pcm, nameSource }: Frame): number =>
    inv.platform === 'google_meet' && nameSource === 'inferred' ? tsMs - lengthMs(pcm) : tsMs;
  const streams = new ParticipantStreams(inv.platform === 'google_meet');
  let said: SoundOff | null = 'notice_pending';
  /** The open streams, with their names: stated only while sound goes out. */
  const standing = (): Message[] => (said === null ? streams.open() : []);
  const soundState = (): SoundState => ({ type: 'sound_state', on: said === null, reason: said, at_ms: now() });
  /** When sound was last allowed: what began before that was said to nobody but the meeting. */
  let allowedAtMs = 0;
  /** Why no sound goes out; null while it may. */
  const off = (): SoundOff | null => told.off ?? joinings.off;
  const changed = (): void => {
    if (gate.closedFor || off() === said) return;
    said = off();
    if (!said) allowedAtMs = now();
    console.log(`[bot] participant audio: ${said ? `no sound (${said})` : 'sound goes out'}`);
    // Sound that waits was said before somebody joined, to people who were told, and is still sent on this connection; without a chat nobody can say no to it.
    if (told.off) sender.forget();
    sender.message(soundState());
    // Names wait like sound does: they are stated when it goes on.
    for (const message of standing()) sender.message(message);
  };
  let peopleSeen: () => void = () => {};
  const joinings: Joinings = new Joinings(() => chat.postNotice(), () => told.off === null && !gate.closedFor, changed, now, overrides.joinings);
  const told: Told = new Told(() => chat.isRead(), changed, overrides.askChatEveryMs);
  const greeting = (): Message[] => [{
    type: 'hello',
    version: VERSION,
    meeting_id: inv.meeting_id ?? null,
    platform: inv.platform,
    native_meeting_id: inv.nativeMeetingId ?? null,
    connection_id: inv.connectionId ?? null,
    format: { encoding: 'pcm_s16le', sample_rate: 16000, channels: 1 },
  }, soundState(), ...standing()];
  const sender = new Sender({
    log: (line) => console.log(`[bot] participant audio: ${line}`),
    ...overrides,
    ...target,
    greeting,
    soundOn: () => said === null,
  });
  const stopReading = gate.onPass((frame: Frame) => {
    if (off()) return;
    try {
      const beganMs = began(frame);
      if (beganMs < allowedAtMs) return;
      const { stream, sequence, news } = streams.place(frame);
      for (const message of news) sender.message(message);
      sender.sound(soundFrame(stream, sequence, beganMs, frame.pcm), beganMs);
    } catch (e) {
      console.error(`[bot] participant audio: frame dropped: ${(e as Error).name}`);   // the other readers go on
    }
  });
  const stopListening = gate.onRefusal(() => {
    sender.forget();
    for (const message of streams.closeOut(gate, now())) sender.message(message);
    for (const message of standing()) sender.message(message);
    const off = gate.closedFor === 'chat_not_readable' ? 'chat_unreadable' : gate.closedFor;   // the receiver's word for it
    if (off && off !== said) { said = off; sender.message(soundState()); }
  });
  let closing: Promise<void> | undefined;
  return {
    people(seen) {
      joinings.saw(seen);
      if (seen.readable) peopleSeen();
    },
    async beforeNotice() {
      if (joinings.off === 'joinings_unseen') {
        await new Promise<void>((resolve) => { peopleSeen = resolve; setTimeout(resolve, overrides.peopleWaitMs ?? PEOPLE_WAIT_MS).unref?.(); });
      }
      joinings.firstNoticeBegins();
    },
    notice(seen) {
      if (seen) joinings.firstNoticeStands();
      told.notice(seen);
    },
    close: () => {
      told.end(); joinings.end(); stopReading();
      closing ??= sender.close().finally(stopListening);     // a refusal still counts while the last sound goes out
      return closing;
    },
  };
}
