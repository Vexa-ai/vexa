/** The platforms this module joins, and how a meeting URL names its platform. */
import { isTelemostHost } from "./telemost/join";
import { isZoomHost } from "./zoom/hosts";
import { redactMeetingUrl } from "./shared/url-redaction";

export type Platform = "google_meet" | "teams" | "zoom" | "jitsi" | "nextcloud_talk" | "telemost";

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
    if (host === "teams.microsoft.com" || host.endsWith(".teams.microsoft.com") || host === "teams.live.com") return "teams";
    if (isZoomHost(host)) return "zoom";
    if (host === "meet.jit.si" || host === "8x8.vc" || host.endsWith(".8x8.vc")) return "jitsi";
    if (isTelemostHost(host)) return "telemost";
  } catch { /* fall through to throw below */ }
  throw new Error(`Cannot infer platform from meeting URL: ${redactMeetingUrl(meetingUrl)}`);
}
