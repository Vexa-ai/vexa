import { Page } from "playwright";
import { redactMeetingUrl } from "../shared/url-redaction";

// Talk's own verdicts over its OCS API, fetched inside the page so they ride the session cookie and
// stay independent of the UI language.

export interface TalkCall {
  /** scheme + host + sub-path install prefix; OCS lives under it */
  origin: string;
  token: string;
  /** the call page as given (keeps an /index.php prefix) */
  url: string;
}

/** Parse `https://<host>[/<prefix>][/index.php]/call/<token>`; throws on anything else. */
export function parseTalkCallUrl(meetingUrl: string): TalkCall {
  let url: URL;
  try {
    url = new URL(meetingUrl);
  } catch {
    throw new Error(`Invalid Nextcloud Talk URL: ${redactMeetingUrl(meetingUrl)}`);
  }
  const m = url.pathname.match(/^(.*?)(?:\/index\.php)?\/call\/([A-Za-z0-9]{1,64})\/?$/);
  if (url.protocol !== "https:" || !m) {
    throw new Error(`Not a Nextcloud Talk call URL (expected https://<host>/call/<token>): ${redactMeetingUrl(meetingUrl)}`);
  }
  return { origin: url.origin + m[1], token: m[2], url: url.origin + url.pathname };
}

export interface TalkRoomState {
  status: number;
  hasCall?: boolean;
  participantFlags?: number;
  lobbyState?: number;
  participantType?: number;
}

async function ocs(page: Page, method: "GET" | "DELETE", url: string): Promise<{ status: number; data?: any }> {
  return await page.evaluate(async ({ method, url }) => {
    try {
      const r = await fetch(url, {
        method, credentials: "same-origin",
        headers: { "OCS-APIRequest": "true", Accept: "application/json" },
      });
      let data: any;
      try { data = (await r.json())?.ocs?.data; } catch { /* non-JSON body */ }
      return { status: r.status, data };
    } catch { return { status: 0 }; }
  }, { method, url });
}

// The call each page joined. The page's own address names the call only while the page is on it; a page
// that moved to another page of the same server still has its call here.
const joinedCalls = new WeakMap<object, TalkCall>();

/** Remember the call this page joins; the room reads and the leave use it from then on. */
export function rememberTalkCall(page: Page, call: TalkCall): void {
  joinedCalls.set(page as unknown as object, call);
}

/** The call the page joined, or the one its address names when it joined none here. */
function callOf(page: Page): TalkCall {
  return joinedCalls.get(page as unknown as object) ?? parseTalkCallUrl(page.url());
}

export async function getTalkRoom(page: Page): Promise<TalkRoomState> {
  const call = callOf(page);
  const res = await ocs(page, "GET", `${call.origin}/ocs/v2.php/apps/spreed/api/v4/room/${call.token}`);
  if (res.status !== 200) return { status: res.status };
  const data = res.data ?? {};
  return {
    status: 200,
    hasCall: !!data.hasCall,
    participantFlags: Number(data.participantFlags ?? 0),
    lobbyState: Number(data.lobbyState ?? 0),
    participantType: Number(data.participantType ?? 0),
  };
}

/** Leave the call server-side; idempotent. */
export async function leaveTalkCall(page: Page): Promise<number> {
  const call = callOf(page);
  return (await ocs(page, "DELETE", `${call.origin}/ocs/v2.php/apps/spreed/api/v4/call/${call.token}`)).status;
}

/** Lobby closed and the bot is not a moderator (owner 1, moderator 2, guest moderator 6). */
export function inLobby(room: TalkRoomState): boolean {
  return room.lobbyState === 1 && ![1, 2, 6].includes(room.participantType ?? 0);
}
