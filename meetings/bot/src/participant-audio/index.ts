/**
 * The live sound of each participant, sent to the address its owner saved (participant-audio.v1). The folder's one door.
 *
 * It reads the sound the refusal gate lets through and keeps no second capture. Without `participantAudio` in the launch
 * nothing here runs.
 */
import type { Invocation } from '../config/index.js';
import type { Frame, RefusalGate } from '../refusal/gate.js';
import type { Message } from './messages.js';
import { Sender, type SenderOptions } from './sender.js';
import { ParticipantStreams } from './streams.js';
import { soundFrame, VERSION } from './wire.js';

export interface ParticipantAudio {
  close(): Promise<void>;
}

const SAMPLES_PER_MS = 16;

/** Where each participant's sound comes apart. Elsewhere the bot hears one mix, and no part of a mix is one person's. */
const SEPARATE = new Set(['google_meet', 'zoom']);
/** Separate too, and switched off: nobody in a Zoom meeting can refuse through the bot, which does not read the chat there. */
const OFF: ReadonlySet<string> = new Set(['zoom']);

export function createParticipantAudio(
  inv: Invocation,
  gate: RefusalGate,
  overrides: Partial<Pick<SenderOptions, 'dial' | 'resolver' | 'now' | 'retryMs' | 'log'>> & { off?: ReadonlySet<string> } = {},
): ParticipantAudio | undefined {
  const target = inv.participantAudio;
  if (!target) return undefined;
  if (!SEPARATE.has(inv.platform)) {
    console.error(`[bot] participant audio: not sent, ${inv.platform} gives one mixed sound`);
    return undefined;
  }
  if ((overrides.off ?? OFF).has(inv.platform)) {
    console.error(`[bot] participant audio: not sent, nobody in a ${inv.platform} meeting could refuse it`);
    return undefined;
  }
  const now = overrides.now ?? Date.now;
  /** The time of the frame's first sample. The Google Meet page stamps a frame when it is full, the Zoom page when it began. */
  const began = ({ tsMs, pcm, nameSource }: Frame): number =>
    inv.platform === 'google_meet' && nameSource === 'inferred' ? tsMs - pcm.length / SAMPLES_PER_MS : tsMs;
  const streams = new ParticipantStreams(inv.platform === 'google_meet');
  const greeting = (): Message[] => [{
    type: 'hello',
    version: VERSION,
    meeting_id: inv.meeting_id ?? null,
    platform: inv.platform,
    native_meeting_id: inv.nativeMeetingId ?? null,
    connection_id: inv.connectionId ?? null,
    format: { encoding: 'pcm_s16le', sample_rate: 16000, channels: 1 },
  }, ...streams.open()];
  const sender = new Sender({
    log: (line) => console.log(`[bot] participant audio: ${line}`),
    ...overrides,
    ...target,
    greeting,
  });
  const stopReading = gate.onPass((frame: Frame) => {
    try {
      const beganMs = began(frame);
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
    for (const message of streams.open()) sender.message(message);
  });
  return {
    close: () => { stopReading(); stopListening(); return sender.close(); },
  };
}
