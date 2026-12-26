// Opens a Nextcloud Talk call, sending the bot's login only to the hosts the deployment allows.
import { Page, Route } from "playwright";
import { log, callJoiningCallback } from "../_host";
import { BotConfig } from "../_host";
import { AdmissionError } from "../shared/admission";
import { parseTalkCallUrl, getTalkRoom, rememberTalkCall } from "./api";

export function talkBotCredentials(env: NodeJS.ProcessEnv = process.env): { user: string; password: string } | null {
  const user = env.NEXTCLOUD_BOT_USER?.trim();
  const password = env.NEXTCLOUD_BOT_PASSWORD?.trim();
  return user && password ? { user, password } : null;
}

/** Only hosts in VEXA_NEXTCLOUD_HOSTS (the list meeting-api enforces) ever see the login. */
export function talkHostAllowed(origin: string, env: NodeJS.ProcessEnv = process.env): boolean {
  const hosts = (env.VEXA_NEXTCLOUD_HOSTS || "").split(",").map((h) => h.trim().toLowerCase()).filter(Boolean);
  try { return hosts.includes(new URL(origin).host.toLowerCase()); } catch { return false; }
}

/** Sends the routed request once with the login. A redirect is refused, not followed: Playwright's
 *  route.continue() would carry the header to the redirect target too. Answers false on a 3xx. */
export async function sendWithLogin(route: Route, authorization: string): Promise<boolean> {
  const response = await route.fetch({ headers: { ...route.request().headers(), authorization }, maxRedirects: 0 });
  if (response.status() >= 300 && response.status() < 400) {
    await route.abort();
    return false;
  }
  await route.fulfill({ response });
  return true;
}

export async function joinNextcloudTalkMeeting(
  page: Page,
  meetingUrl: string,
  _botName: string,
  botConfig: BotConfig,
): Promise<void> {
  if (!page) throw new Error("[NextcloudTalk] Page is required for Nextcloud Talk join");
  const call = parseTalkCallUrl(meetingUrl);
  rememberTalkCall(page, call);
  const creds = talkBotCredentials();
  if (!creds) {
    log("[NextcloudTalk] NEXTCLOUD_BOT_USER or NEXTCLOUD_BOT_PASSWORD is not set in the bot environment");
    throw new AdmissionError("auth_session_missing",
      "[NextcloudTalk] this deployment has no Nextcloud account for its bot");
  }
  if (!talkHostAllowed(call.origin)) {
    throw new AdmissionError("auth_session_missing",
      `[NextcloudTalk] ${new URL(call.origin).hostname} is not in VEXA_NEXTCLOUD_HOSTS — refusing to sign in there`);
  }

  // The login form refuses app passwords, but one Basic-auth request opens a session. Only this
  // exact URL carries the header; the session cookie carries everything after it.
  const authorization = "Basic " + Buffer.from(`${creds.user}:${creds.password}`).toString("base64");
  const onlyCallUrl = (u: URL) => u.href === call.url;
  let redirected = false;
  const addAuth = async (route: Route) => { redirected = !(await sendWithLogin(route, authorization)); };
  await page.route(onlyCallUrl, addAuth);
  try {
    log(`[NextcloudTalk] Navigating to: ${call.url}`);
    await page.goto(call.url, { waitUntil: "domcontentloaded", timeout: 60000 });
  } catch (e) {
    if (!redirected) throw e;
  } finally {
    await page.unroute(onlyCallUrl, addAuth).catch(() => {});
  }
  if (redirected) {
    throw new AdmissionError("auth_session_missing",
      "[NextcloudTalk] the call page answered a redirect; the login is not sent on to it");
  }
  if (new URL(page.url()).pathname.endsWith("/login") || (await getTalkRoom(page)).status === 401) {
    throw new AdmissionError("auth_session_missing",
      `[NextcloudTalk] Nextcloud refused the bot login for user '${creds.user}'`);
  }
  log(`[NextcloudTalk] Signed in as '${creds.user}'`);
  await callJoiningCallback(botConfig);
}
