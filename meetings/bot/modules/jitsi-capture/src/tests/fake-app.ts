/**
 * Jitsi's own page state as the module reads it: `APP.store` with participants and chat, and `APP.conference`
 * with the call that sends a message. A test changes `fakeState` and waits one poll.
 */
type Participant = { id: string; name: string };
export const fakeState: any = {
  "features/base/participants": {
    local: { id: "self1", name: "Vexa" } as Participant,
    remote: new Map<string, Participant>([
      ["p1", { id: "p1", name: "Alice" }],
      ["p2", { id: "p2", name: "Bob" }],
    ]),
    dominantSpeaker: undefined as string | undefined,
  },
  "features/chat": { messages: [] as any[] },
};
/** What the conference was asked to send. */
export const sent: string[] = [];
(globalThis as any).APP = {
  store: { getState: () => fakeState },
  conference: { _room: { sendTextMessage: (t: string) => sent.push(t) } },
};

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
