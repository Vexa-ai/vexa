/** The platforms this module joins, and how a meeting URL names its platform. */
import { isZoomHost } from "./zoom/hosts";
import { redactMeetingUrl } from "./shared/url-redaction";
import { isTeamsMeetingUrl } from "./msteams/auth-redirect";

export type Platform = "google_meet" | "teams" | "zoom" | "jitsi" | "nextcloud_talk";

/** Infer the platform from the meeting URL. Throws on an unrecognized host. */
export function resolvePlatform(meetingUrl: string): Platform {
  // Zoom's own hosts only (zoom/hosts.ts) — white-label portals (LFX etc.) can't be
  // inferred from the URL; the embedder passes platform: "zoom" explicitly.
  // Same rule for Jitsi: only the canonical public deployments are inferable —
  // a self-hosted Jitsi lives on an arbitrary host, so the embedder passes
  // platform: "jitsi" explicitly.
  try {
    const host = new URL(meetingUrl).hostname;
    if (host === "meet.google.com") return "google_meet";
    // Teams' web-client hosts are one list (msteams/auth-redirect.ts TEAMS_HOST_SUFFIXES).
    if (isTeamsMeetingUrl(meetingUrl)) return "teams";
    if (isZoomHost(host)) return "zoom";
    if (host === "meet.jit.si" || host === "8x8.vc" || host.endsWith(".8x8.vc")) return "jitsi";
  } catch { /* fall through to throw below */ }
  throw new Error(`Cannot infer platform from meeting URL: ${redactMeetingUrl(meetingUrl)}`);
}
