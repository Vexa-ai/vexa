/**
 * Turn a Zoom invite link into the web-client address the bot opens.
 *
 * Only a canonical zoom.us link is rewritten. A link on an organization's own portal is returned
 * as it is: such portals add steps of their own (consent, a captcha, a sign-in) that only a person
 * can pass, and skipping the portal would leave nobody able to help.
 */
import { isZoomHost, zoomWebClientHost } from './hosts';
import { redactMeetingUrl, redactUrlsIn } from '../shared/url-redaction';

// NOTE vs the monolith: the audio-join flow (prepareZoomWebMeeting) and the
// per-speaker capture pipeline are RECORDING/HOST concerns and stay outside
// this brick. The join layer only enters and observes; the "Allow" permission
// clicks below remain because Zoom gates ADMISSION-adjacent UI behind them.

/**
 * Build the Zoom Web Client URL from a meeting invite URL.
 * Input:  https://us05web.zoom.us/j/84000000051?pwd=...
 * Output: https://app.zoom.us/wc/84000000051/join?pwd=...
 *
 * For Zoom Events URLs (events.zoom.us/ejl/...) the URL is returned as-is
 * because the events page handles its own redirect to the web client.
 *
 * v0.10.5 — White-label / enterprise URL support. Some organizations
 * front Zoom behind their own portal:
 *   https://zoom-lfx.platform.linuxfoundation.org/meeting/96000000084?password=...
 *   https://corp.example.com/m/96000000084?password=...
 * Two questions arise:
 *   (a) Can we navigate the canonical Zoom web client directly,
 *       skipping the portal? Sometimes — if the portal is just a
 *       branded landing page that proxies to the same /wc/ flow.
 *   (b) Should we? NO. Many portals (LFX, AWS Chime, Bloomberg) embed
 *       extra steps the user must complete in-page (T&C consent,
 *       guest-name pre-fill, captcha, magic-link auth). Bypassing
 *       them means the bot sometimes joins, but the user can never
 *       VNC in and assist when it doesn't.
 *
 * Strategy: ONLY rewrite when the host is one of Zoom's own (hosts.ts)
 * AND the path matches /j/<digits>. Anything else returns as-is and the
 * bot navigates the original URL — letting a human VNC in to click through
 * whatever extra page the portal renders. Once past the portal, the bot's
 * selector waits pick up from the standard Zoom pre-join page (name input, etc.).
 *
 * The government cloud (zoomgov.com) is Zoom itself on its own host: same paths, its own web client.
 *
 * One portal is skipped when it can be: the Linux Foundation's LFX renders its own form with no Zoom
 * name field, and its /meeting/<digits> IS the Zoom meeting id. The `password` in that link is the
 * portal's own token, not the Zoom passcode, so the link goes to the web client only when the
 * request carried the passcode, which the bot then types into Zoom's field.
 */
const LFX_HOST = 'zoom-lfx.platform.linuxfoundation.org';

export function buildZoomWebClientUrl(meetingUrl: string, opts: { passcode?: string } = {}): string {
  try {
    const url = new URL(meetingUrl);

    // Zoom Events URLs — return as-is; the events page redirects to the web client
    if (url.hostname === 'events.zoom.us') {
      return meetingUrl;
    }

    // Already a web client URL. The path decides: a query value that happens to contain "/wc/" must
    // not send the bot to the original link. A link copied from a browser's address bar carries that
    // browser's session (fromPWA, _x_zm_rtaid, wpk), and Zoom answers those with its app launcher, which has no
    // name field: on Zoom's own hosts only the meeting id and `pwd` are kept. Any other form stays as it is.
    if (url.pathname.includes('/wc/')) {
      const wcId = isZoomHost(url.hostname)
        && url.pathname.match(/^\/wc\/(?:join\/)?(\d{9,11})(?:\/(?:join|start)?)?$/)?.[1];
      if (!wcId) return meetingUrl;
      const clean = new URL(`https://${zoomWebClientHost(url.hostname)}/wc/${wcId}/join`);
      const wcPwd = url.searchParams.get('pwd');
      if (wcPwd) clean.searchParams.set('pwd', wcPwd);
      return clean.toString();
    }

    // For Zoom's own hosts (hosts.ts: exact or a subdomain, NOT
    // zoom-lfx.platform.linuxfoundation.org) we rewrite to the web-client
    // URL — gives a faster, more reliable join (no portal, no redirects).
    if (isZoomHost(url.hostname)) {
      // /j/<id> is the invite link, /w/<id> the webinar link, /s/<id> the host's start link. All
      // three name the same kind of meeting id (9-11 digits), and it is read only from the start of
      // the path. The bot always joins as a participant: the result is the web client's join page,
      // and only `pwd` is carried over. The host token `zak` is never forwarded, and neither is the
      // registration token `tk`: that the web client's join page accepts it is not established.
      const pathMatch = url.pathname.match(/^\/[jsw]\/(\d{9,11})(?!\d)/i);
      const meetingId = pathMatch?.[1];
      if (!meetingId || url.username || url.password) {
        throw new Error(`Cannot extract meeting ID from Zoom URL: ${redactMeetingUrl(meetingUrl)}`);
      }
      const pwd = url.searchParams.get('pwd') || '';
      const wcUrl = new URL(`https://${zoomWebClientHost(url.hostname)}/wc/${meetingId}/join`);
      if (pwd) wcUrl.searchParams.set('pwd', pwd);
      return wcUrl.toString();
    }

    if (url.hostname === LFX_HOST && opts.passcode?.trim()) {
      const lfxId = url.pathname.match(/^\/meeting\/(\d{9,11})\/?$/)?.[1];
      if (lfxId) return `https://app.zoom.us/wc/${lfxId}/join`;
    }

    // White-label / enterprise portal — return as-is so the bot navigates
    // the portal page. The user can VNC in and assist with any
    // extra-step UI (T&C, guest-name confirm, etc.). Bot picks back up
    // once Zoom's pre-join name input renders.
    return meetingUrl;
  } catch (err: any) {
    // If already a web client URL or unrecognised format, return as-is
    if (meetingUrl.includes('/wc/')) return meetingUrl;
    throw new Error(`Invalid Zoom meeting URL: ${redactMeetingUrl(meetingUrl)} — ${redactUrlsIn(err.message)}`);
  }
}
