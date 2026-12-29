// Reads the platform and meeting from a pasted link.
import type { Platform } from "@/types/vexa";

export interface ParsedMeetingInput {
  platform: Platform;               // best guess; with platformNeeded=true, caller must override with user pick
  meetingId: string;                // best-effort ID extraction; may be empty when platformNeeded=true
  passcode?: string;
  originalUrl?: string;
  platformNeeded?: boolean;         // v0.10.5: white-label / enterprise URLs — UI must ask user; default platform here is just a placeholder
}

/** Percent-decode `s` without ever throwing: a stray `%` or a truncated `%2` stays verbatim, and an
 *  escape run that is not valid UTF-8 still decodes its ASCII escapes (`%3a` → `:`, `%40` → `@`).
 *  `decodeURIComponent` throws a URIError on any of those, and the join form parses while it renders,
 *  so a throw there takes the page down. */
function lenientDecode(s: string): string {
  return s.replace(/(?:%[0-9a-f]{2})+/gi, (run) => {
    try {
      return decodeURIComponent(run);
    } catch {
      return run.replace(/%[0-7][0-9a-f]/gi, (escape) => decodeURIComponent(escape));
    }
  });
}

/** The Teams web-client hosts (each also covers its subdomains): world-wide, personal, the GCC-High/DoD clouds
 *  and the cloud.microsoft rename. The one list this parser reads a Teams link by. */
export const TEAMS_HOSTS = ["teams.microsoft.com", "teams.live.com", "teams.microsoft.us", "teams.cloud.microsoft"];

/** The meeting path of a Teams link: `/l/meetup-join/<thread>/…` or `/meet/<id>`. */
const teamsPathRegex = /^https?:\/\/[^/?#]+\/(?:l\/meetup-join|meet)\/([^\s?#]+)/i;

/** True when `host` is a Teams host or a subdomain of one. */
function isTeamsHost(host: string): boolean {
  const h = host.toLowerCase();
  return TEAMS_HOSTS.some((t) => h === t || h.endsWith(`.${t}`));
}

const LINK_BRACKETS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

/** A word without what closes the sentence around it: dots, commas and semicolons at its end, and a closing bracket
 *  only when the word holds no opening one for it (`(see https://…/meet/1)` loses `)`, `…?context={"Tid":"1"}` keeps
 *  its `}`). */
function trimLinkEnd(word: string): string {
  let w = word;
  for (;;) {
    const last = w.slice(-1);
    if (last === "." || last === "," || last === ";") {
      w = w.slice(0, -1);
      continue;
    }
    const open = LINK_BRACKETS[last];
    if (open && w.split(open).length - 1 < w.split(last).length - 1) {
      w = w.slice(0, -1);
      continue;
    }
    return w;
  }
}

/** The first Teams link in pasted text (a bare link, a sentence, a whole invitation, `<link>`), with its scheme;
 *  null when there is none. Each whitespace- or angle-bracket-separated word is read as a URL and its parsed hostname
 *  compared, so a host that only begins with a Teams host (teams.cloud.microsoft.evil.example), a Teams host named
 *  in a path or query, or user info before another host is not a Teams link. */
function teamsLinkIn(text: string): string | null {
  for (const word of text.split(/[\s<>]+/)) {
    const token = trimLinkEnd(word.replace(/^[(\[{]+/, ""));
    if (!token) continue;
    const url = /^https?:\/\//i.test(token) ? token : `https://${token}`;
    try {
      if (isTeamsHost(new URL(url).hostname)) return url;
    } catch {
      /* not a URL */
    }
  }
  return null;
}

// Parse Google Meet, Zoom, or Teams URL/meeting ID
export function parseMeetingInput(input: string): ParsedMeetingInput | null {
  const trimmed = input.trim();
  if (!trimmed) return null;
  // Google Meet URL patterns
  // https://meet.google.com/abc-defg-hij
  // meet.google.com/abc-defg-hij
  const googleMeetUrlRegex = /(?:https?:\/\/)?meet\.google\.com\/([a-z]{3}-[a-z]{4}-[a-z]{3})/i;
  const googleMeetMatch = trimmed.match(googleMeetUrlRegex);
  if (googleMeetMatch) {
    return { platform: "google_meet", meetingId: googleMeetMatch[1].toLowerCase() };
  }

  // Direct Google Meet code (abc-defg-hij)
  const googleMeetCodeRegex = /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/i;
  if (googleMeetCodeRegex.test(trimmed)) {
    return { platform: "google_meet", meetingId: trimmed.toLowerCase() };
  }

  // Microsoft Teams URL patterns
  // https://teams.microsoft.com/l/meetup-join/...
  // https://teams.live.com/meet/9300000000034?p=TESTTEAMSPASSCODE2
  // https://teams.cloud.microsoft/meet/2345678901234?p=abc
  const teamsLink = teamsLinkIn(trimmed);
  const teamsMatch = teamsLink?.match(teamsPathRegex);
  if (teamsLink && teamsMatch) {
    // Extract meeting ID and passcode from the URL
    const meetingPath = teamsMatch[1];
    // URL decode and extract the meeting thread id
    const decodedPath = lenientDecode(meetingPath);
    const meetingId = decodedPath.split('/')[0] || decodedPath;

    // Extract passcode from query parameter (p=...)
    const passcodeMatch = teamsLink.match(/[?&]p=([^&]+)/i);
    const passcode = passcodeMatch ? lenientDecode(passcodeMatch[1]) : undefined;

    // The link alone, as pasted — Teams domains vary (TEAMS_HOSTS)
    // and the bot needs the exact URL to join successfully
    return { platform: "teams", meetingId, passcode, originalUrl: teamsLink };
  }

  // Zoom URL patterns
  // https://zoom.us/j/85000000071?pwd=xxx
  // https://us05web.zoom.us/j/85000000071?pwd=xxx
  const zoomUrlRegex = /(?:https?:\/\/)?(?:[\w-]+\.)?zoom\.us\/j\/(\d+)/i;
  const zoomMatch = trimmed.match(zoomUrlRegex);
  if (zoomMatch) {
    const passcodeMatch = trimmed.match(/[?&]pwd=([^&]+)/i);
    const passcode = passcodeMatch ? lenientDecode(passcodeMatch[1]) : undefined;
    // Preserve original URL — the API requires meeting_url for zoom/jitsi joins,
    // and the submit path only forwards request.meeting_url when originalUrl is
    // present (mirrors the Teams branch above).
    const originalUrl = trimmed.startsWith('http') ? trimmed : `https://${trimmed}`;
    return { platform: "zoom", meetingId: zoomMatch[1], passcode, originalUrl };
  }

  // Zoom meeting ID (9-11 digits)
  if (/^\d{9,11}$/.test(trimmed)) {
    return { platform: "zoom", meetingId: trimmed };
  }

  // Teams meeting ID (longer numeric strings)
  if (/^\d{12,}$/.test(trimmed)) {
    return { platform: "teams", meetingId: trimmed };
  }

  // Generic Teams detection - any other path on a Teams host
  if (teamsLink) {
    // Try to extract any usable ID
    const genericId = teamsLink.replace(/^https?:\/\//i, '').split('/').pop()?.split('?')[0];
    if (genericId) {
      // Also try to extract passcode from query string
      const passcodeMatch = teamsLink.match(/[?&]p=([^&]+)/i);
      const passcode = passcodeMatch ? lenientDecode(passcodeMatch[1]) : undefined;
      return { platform: "teams", meetingId: genericId, passcode, originalUrl: teamsLink };
    }
  }

  // v0.10.5 — URL looks like a meeting link but vendor isn't recognized
  // (white-label Zoom like Linux Foundation, enterprise SSO portals, etc.).
  // Don't reject. Signal "platformNeeded" so the UI can ask the user
  // which platform this is. Backend's Path 3 (URL + platform) trust
  // model handles it without per-vendor parsers.
  //
  // Heuristic for "looks like a meeting URL":
  //   - starts with http(s):// (clear URL)
  //   - has a path beyond the bare domain
  //   - contains "meeting" / "join" / "zoom" / "meet" / "teams" / digits
  //     in the URL (any one of these is a good signal)
  const urlLikely = /^https?:\/\/[^/]+\/[^/]+/i.test(trimmed) || trimmed.startsWith('http');
  const meetingIshKeywords = /(meeting|join|conference|zoom|meet|teams|webex|google)/i.test(trimmed);
  const hasNumericRun = /\d{9,}/.test(trimmed);
  if (urlLikely && (meetingIshKeywords || hasNumericRun)) {
    // Best-effort extraction (server will redo this; we just hint).
    const numericMatch = trimmed.match(/\b(\d{9,11})\b/);
    const passcodeMatch = trimmed.match(/[?&](?:password|pwd|passcode)=([^&\s]+)/i);
    const originalUrl = trimmed.startsWith('http') ? trimmed : `https://${trimmed}`;
    // Heuristic guess for default platform; UI MUST ask user (platformNeeded=true).
    // If the URL contains "zoom" anywhere, default to zoom; otherwise google_meet.
    // The user's actual pick overrides this.
    const guessPlatform: Platform = trimmed.toLowerCase().includes('zoom') ? 'zoom' : 'google_meet';
    return {
      platform: guessPlatform,
      meetingId: numericMatch ? numericMatch[1] : '',
      passcode: passcodeMatch ? lenientDecode(passcodeMatch[1]) : undefined,
      originalUrl,
      platformNeeded: true,
    };
  }

  return null;
}

/** The platform a bot is sent to and the passcode it carries. A link the parser did not recognise goes to
 *  the platform the person picked; the parser's guess only seeds the picker. A passcode goes to Teams and
 *  Zoom, which take one. */
export function meetingTarget(
  parsed: ParsedMeetingInput,
  picked: Platform,
  typedPasscode: string,
): { platform: Platform; passcode?: string } {
  const platform = parsed.platformNeeded ? picked : parsed.platform;
  const passcode = parsed.passcode || typedPasscode.trim() || undefined;
  return { platform, passcode: platform === "teams" || platform === "zoom" ? passcode : undefined };
}

function hostOf(url: string | undefined): string | null {
  try {
    return url ? new URL(url).host.toLowerCase() : null;
  } catch {
    return null;
  }
}

/** What the platform picker shows after the link changed. A link the parser recognises sets it. For a link it
 *  does not recognise, the parser's guess seeds the picker only when the link is new or its host changed, so
 *  editing the rest of the link keeps what the person picked. */
export function pickerPlatform(previous: ParsedMeetingInput | null, next: ParsedMeetingInput, picked: Platform): Platform {
  if (!next.platformNeeded) return next.platform;
  const sameLink = previous?.platformNeeded && hostOf(previous.originalUrl) !== null
    && hostOf(previous.originalUrl) === hostOf(next.originalUrl);
  return sameLink ? picked : next.platform;
}
