/**
 * The address the bot opens for a Jitsi room: the link as given, plus settings in the URL's hash.
 *
 * Jitsi can be hosted by anyone, so the host is never rewritten. The hash settings make the bot
 * receive-only and name it even where the deployment shows no pre-join screen.
 */
import { redactMeetingUrl, redactUrlsIn } from "../shared/url-redaction";

// NOTE vs the other platforms: Jitsi Meet is SELF-HOSTABLE — meet.jit.si is just
// the canonical public deployment. The join layer therefore never rewrites the
// host: whatever URL the embedder hands in is the deployment we join. Per-speaker
// capture and recording are HOST concerns and stay outside this brick.

/**
 * Build the Jitsi meeting URL the bot navigates to.
 *
 * Input:  https://meet.jit.si/MyRoom            (or any self-hosted host)
 * Output: https://meet.jit.si/MyRoom#config.startWithAudioMuted=true&…
 *
 * Jitsi reads config overrides from URL hash params (`parseURLParams` JSON-parses
 * each value — booleans are bare, strings are double-quoted + URI-encoded). We
 * append:
 *   • config.startWithAudioMuted / startWithVideoMuted — a recorder bot is
 *     receive-only; muting via config is more reliable than clicking the
 *     prejoin toggles across deployment versions.
 *   • userInfo.displayName — so the bot is correctly named even on deployments
 *     that DISABLE the prejoin screen (no name field to type into).
 * Existing hash params are preserved; ours are appended only when absent, so an
 * embedder's explicit overrides always win.
 *
 * The room is the URL path — a deployment may serve rooms at a sub-path
 * (e.g. https://host/jitsi/Room), so any non-empty path is accepted. A bare
 * origin (no room) throws: there is nothing to join.
 */
export function buildJitsiMeetingUrl(
  meetingUrl: string,
  opts: { botName?: string } = {},
): string {
  let url: URL;
  try {
    url = new URL(meetingUrl);
  } catch (err: any) {
    throw new Error(`Invalid Jitsi meeting URL: ${redactMeetingUrl(meetingUrl)} — ${redactUrlsIn(err.message)}`);
  }
  const room = url.pathname.replace(/\/+$/, "");
  if (!room || room === "") {
    throw new Error(`Cannot extract room from Jitsi URL (no path): ${redactMeetingUrl(meetingUrl)}`);
  }

  const existing = url.hash.startsWith("#") ? url.hash.slice(1) : url.hash;
  const parts = existing ? [existing] : [];
  const has = (key: string): boolean => existing.includes(`${key}=`);

  if (!has("config.startWithAudioMuted")) parts.push("config.startWithAudioMuted=true");
  if (!has("config.startWithVideoMuted")) parts.push("config.startWithVideoMuted=true");
  if (opts.botName && !has("userInfo.displayName")) {
    // JSON string value, then URI-encoded. Jitsi decodes it, turns the first "\&" into "&" and curly quotes
    // into straight ones, then JSON.parses it: "&" and the curly quotes go in as \u escapes, which pass
    // those steps unchanged and parse back to the same characters.
    const json = JSON.stringify(opts.botName).replace(/[&\u2018\u2019\u201C\u201D]/g,
      (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
    parts.push(`userInfo.displayName=${encodeURIComponent(json)}`);
  }

  url.hash = parts.join("&");
  return url.toString();
}
