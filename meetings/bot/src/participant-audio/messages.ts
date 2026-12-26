/** The messages of participant-audio.v1, as `meetings/shared/contracts/participant-audio.v1` states them. */

export interface Hello {
  type: 'hello';
  version: 'participant-audio.v1';
  meeting_id: number | null;
  platform: string;
  native_meeting_id: string | null;
  connection_id: string | null;
  format: { encoding: 'pcm_s16le'; sample_rate: 16000; channels: 1 };
}

/** `platform`: the platform says whose sound it is. `inferred`: the bot concluded it. */
export type NameSource = 'inferred' | 'platform';

/** Why no sound goes out: the notice is not in the chat yet, could not be posted, or the bot cannot read the chat;
 *  somebody joined and a new notice is not in the chat yet, or the bot cannot see whether somebody joined; or the meeting's
 *  sound ended for everybody. */
export type SoundOff = 'notice_pending' | 'notice_not_posted' | 'chat_unreadable' | 'somebody_joined' | 'joinings_unseen'
  | 'participant_refused' | 'permission_withdrawn';

/** Whether sound goes out at all: after each `hello`, and whenever it changes. */
export interface SoundState {
  type: 'sound_state';
  on: boolean;
  reason: SoundOff | null;
  at_ms: number;
}

export interface StreamOpened {
  type: 'stream_opened';
  stream: number;
  attribution: 'person' | 'unattributed';
  participant_id: string | null;
  name: string | null;
  name_source: NameSource | null;
}

export interface StreamNamed {
  type: 'stream_named';
  stream: number;
  name: string;
  name_source: NameSource;
  previous: string | null;
}

export interface StreamClosed {
  type: 'stream_closed';
  stream: number;
  reason: 'participant_refused' | 'permission_withdrawn';
  at_ms: number;
}

export interface Gap {
  type: 'gap';
  from_ms: number;
  to_ms: number;
  frames: number;
  reason: 'slow_receiver' | 'disconnected';
}

export interface Bye { type: 'bye' }

export type Message = Hello | SoundState | StreamOpened | StreamNamed | StreamClosed | Gap | Bye;
