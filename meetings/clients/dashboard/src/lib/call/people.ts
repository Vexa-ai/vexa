/** Who is in the room, read off the LiveKit room into plain values the page draws. */
import { Track, type Participant, type RemoteAudioTrack, type Room } from "livekit-client";

/** The attribute the server writes on a participant: their words are transcribed, or not. */
export const TRANSCRIBE_ATTRIBUTE = "vexa.transcribe";

export interface CallPerson {
  id: string;
  name: string;
  self: boolean;
  speaking: boolean;
  microphone: boolean;
  /** False when they asked for their words not to be transcribed. */
  transcribed: boolean;
  camera: Track | null;
  screen: Track | null;
}

export interface CallState {
  people: CallPerson[];
  /** Sound to play: everyone's microphone and shared screen but your own. */
  sound: { id: string; track: RemoteAudioTrack }[];
  meetingId: number | null;
  transcribed: boolean;
  /** The call's meeting has ended while people are still in the room. */
  transcriptionEnded: boolean;
}

const live = (person: Participant, source: Track.Source): Track | null => {
  const publication = person.getTrackPublication(source);
  return publication && !publication.isMuted ? (publication.track ?? null) : null;
};

export function personOf(participant: Participant): CallPerson {
  return {
    id: participant.identity,
    name: participant.name || participant.identity,
    self: participant.isLocal,
    speaking: participant.isSpeaking,
    microphone: participant.isMicrophoneEnabled,
    transcribed: participant.attributes[TRANSCRIBE_ATTRIBUTE] !== "off",
    camera: live(participant, Track.Source.Camera),
    screen: live(participant, Track.Source.ScreenShare),
  };
}

/** The room's notice. One that cannot be read says the call is transcribed: the safe thing to tell people. */
export function noticeOf(metadata: string | undefined): Pick<CallState, "meetingId" | "transcribed" | "transcriptionEnded"> {
  let notice: { transcribed?: unknown; ended?: unknown; meeting_id?: unknown } = {};
  try {
    notice = JSON.parse(metadata || "{}") ?? {};
  } catch {
    // keeps the defaults
  }
  return {
    transcribed: notice.transcribed !== false,
    transcriptionEnded: notice.ended === true,
    meetingId: typeof notice.meeting_id === "number" ? notice.meeting_id : null,
  };
}

export function stateOf(room: Room): CallState {
  const others = [...room.remoteParticipants.values()];
  return {
    ...noticeOf(room.metadata),
    people: [room.localParticipant, ...others].map(personOf),
    sound: others.flatMap((person) =>
      [...person.audioTrackPublications.values()].flatMap((publication) =>
        publication.track ? [{ id: publication.trackSid, track: publication.track as RemoteAudioTrack }] : []
      )
    ),
  };
}

/** What fills the stage and what stands in the strip: a shared screen first, then whoever speaks. */
export function staged(people: CallPerson[], lastSpeaker: string | null) {
  const sharing = people.find((person) => person.screen) ?? null;
  if (sharing) return { sharing, tiles: people };
  const mine = people.filter((person) => person.self);
  const others = people.filter((person) => !person.self);
  others.sort((a, b) => Number(b.id === lastSpeaker) - Number(a.id === lastSpeaker));
  return { sharing: null, tiles: [...others, ...mine] };
}
