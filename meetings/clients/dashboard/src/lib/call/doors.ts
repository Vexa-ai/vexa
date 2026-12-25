/**
 * What the call page asks of the server. A signed-in person's requests go through `/api/vexa` with their session; a
 * guest's go to `/api/call`, which carries no session. The link's secret and the seat travel in the body only.
 */
import { withBasePath } from "@/lib/base-path";

export const ROOM = /^call-[0-9a-f]{12}$/;
export const GUEST_DOORS = ["look", "guest", "choice"] as const;
export type GuestDoor = (typeof GUEST_DOORS)[number];

/** What a person is told before they join. */
export interface CallNotice {
  transcribed: boolean;
  shared_screen_transcribed: boolean;
}

export interface JoinedCall extends CallNotice {
  room: string;
  url: string;
  token: string;
  seat: string;
  identity: string;
  name: string;
  transcribe: boolean;
  owner: boolean;
}

export interface JoinRequest {
  invite: string;
  name: string;
  transcribe: boolean;
  seat?: string;
}

/** A refusal, with the sentence to show. `status` 404 means there is no such call for this person. */
export class CallError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "CallError";
  }
}

async function ask<T>(path: string, method: string, body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch(withBasePath(path), {
      method,
      headers: { "Content-Type": "application/json" },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch {
    throw new CallError("The server does not answer. Check your connection and try again.", 0);
  }
  if (response.status === 204) return undefined as T;
  const answer = await response.json().catch(() => null);
  if (!response.ok) throw new CallError(sentence(answer), response.status);
  return answer as T;
}

/** The sentence of a refusal, in any of the shapes the services answer with. */
function sentence(answer: { detail?: unknown; error?: unknown } | null): string {
  const detail = answer?.detail;
  if (typeof detail === "string") return detail;
  const message = (detail as { message?: unknown } | null | undefined)?.message;
  if (typeof message === "string") return message;
  return typeof answer?.error === "string" ? answer.error : "Something went wrong. Try again.";
}

const asPerson = <T>(path: string, method: string, body?: object) => ask<T>(`/api/vexa/${path}`, method, body);
const asGuest = <T>(door: GuestDoor, room: string, body: object) =>
  ask<T>("/api/call", "POST", { ...body, room, door });

export const callDoors = {
  /** The signed-in person, or null for a guest. */
  async me(): Promise<{ email: string; name: string } | null> {
    const response = await fetch(withBasePath("/api/auth/me")).catch(() => null);
    if (!response?.ok) return null;
    const { user } = await response.json();
    return user ? { email: user.email ?? "", name: user.name ?? "" } : null;
  },
  settings: () => asPerson<{ deployed: boolean } & Partial<CallNotice>>("calls", "GET"),
  async start(): Promise<string> {
    const meeting = await asPerson<{ native_meeting_id: string }>("bots", "POST", { platform: "vexa_call" });
    return meeting.native_meeting_id;
  },
  link: async (room: string, renew = false) =>
    (await asPerson<{ invite: string }>(`calls/${room}/link`, "POST", { renew })).invite,
  look: (room: string, invite: string) => asGuest<CallNotice>("look", room, { invite }),
  join: (room: string, signedIn: boolean, request: JoinRequest) =>
    signedIn
      ? asPerson<JoinedCall>(`calls/${room}/join`, "POST", request)
      : asGuest<JoinedCall>("guest", room, request),
  choose: (room: string, seat: string, transcribe: boolean) =>
    asGuest<{ transcribe: boolean }>("choice", room, { seat, transcribe }),
  remove: (room: string, identity: string) =>
    asPerson<void>(`calls/${room}/participants/${encodeURIComponent(identity)}`, "DELETE"),
  end: (room: string) => asPerson<void>(`calls/${room}`, "DELETE"),
};

/** What the lobby says of a call that is not started yet. */
export const NEW_CALL = "new";

/** The room and link a person joins by. A call that is not started yet is started once: `kept` hears of the room as
 *  soon as it exists, so a link that failed to come is asked again for that room, and pressing again starts no
 *  second call. */
export async function callToJoin(
  call: { room: string; invite: string },
  kept: (room: string, invite: string) => void,
  doors: Pick<typeof callDoors, "start" | "link"> = callDoors,
): Promise<{ room: string; invite: string }> {
  let { room, invite } = call;
  if (room === NEW_CALL) {
    room = await doors.start();
    kept(room, invite);
  }
  if (!invite) {
    invite = await doors.link(room);
    kept(room, invite);
  }
  return { room, invite };
}

/** The address to send to others. */
export const callLink = (origin: string, room: string, invite: string) =>
  `${origin}${withBasePath(`/call/${room}`)}#${invite}`;
