import { describe, expect, it } from "vitest";
import { Track, type Participant } from "livekit-client";
import { noticeOf, personOf, staged, type CallPerson } from "@/lib/call/people";

const track = { kind: "video" } as unknown as Track;
const participant = (over: object = {}) =>
  ({
    identity: "g:0123456789abcdef", name: "Lin (guest)", isLocal: false, isSpeaking: false, isMicrophoneEnabled: true,
    attributes: {}, getTrackPublication: () => undefined, ...over,
  }) as unknown as Participant;
const person = (id: string, over: Partial<CallPerson> = {}): CallPerson => ({
  id, name: id, self: false, speaking: false, microphone: true, transcribed: true, camera: null, screen: null, ...over,
});

describe("a person in the call", () => {
  it("is shown under the name the server gave them", () => {
    expect(personOf(participant()).name).toBe("Lin (guest)");
  });
  it("is transcribed unless the server says they refused", () => {
    expect(personOf(participant()).transcribed).toBe(true);
    expect(personOf(participant({ attributes: { "vexa.transcribe": "on" } })).transcribed).toBe(true);
    expect(personOf(participant({ attributes: { "vexa.transcribe": "off" } })).transcribed).toBe(false);
  });
  it("has a camera only while it is on", () => {
    const publishing = (isMuted: boolean) =>
      participant({ getTrackPublication: (source: Track.Source) => (source === Track.Source.Camera ? { track, isMuted } : undefined) });
    expect(personOf(publishing(false)).camera).toBe(track);
    expect(personOf(publishing(true)).camera).toBeNull();
    expect(personOf(publishing(false)).screen).toBeNull();
  });
});

describe("the room's notice", () => {
  it("says the call is transcribed whenever it does not plainly say otherwise", () => {
    for (const metadata of [undefined, "", "{", "null", "{}", '{"transcribed":true}']) {
      expect(noticeOf(metadata).transcribed).toBe(true);
    }
    expect(noticeOf('{"transcribed":false}').transcribed).toBe(false);
  });
  it("names the meeting and its end", () => {
    expect(noticeOf('{"transcribed":true,"meeting_id":7,"ended":true}')).toEqual({
      transcribed: true, meetingId: 7, transcriptionEnded: true,
    });
  });
});

describe("the stage", () => {
  const me = person("me", { self: true });
  it("puts others first, whoever spoke last before them, and you at the end", () => {
    const { tiles } = staged([me, person("a"), person("b")], "b");
    expect(tiles.map(({ id }) => id)).toEqual(["b", "a", "me"]);
  });
  it("gives a shared screen the stage, with everyone beside it", () => {
    const sharer = person("a", { screen: track });
    const view = staged([me, sharer], null);
    expect(view.sharing).toBe(sharer);
    expect(view.tiles).toHaveLength(2);
  });
});
