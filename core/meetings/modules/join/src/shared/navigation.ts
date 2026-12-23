/**
 * The navigation to the meeting page, tried again when the NETWORK failed it (name resolution or the
 * connection), never when the platform answered. A bot host under load can fail one name lookup and
 * serve the next, and without this that one lookup ends the meeting. Tries are bounded; when all of
 * them fail, the reason names the network code. Anything else Playwright throws (a timeout, an aborted
 * load, a crash) is rethrown at once, URL-redacted.
 */
import type { Page } from "playwright";
import { log } from "../_host";
import { AdmissionError } from "./admission";
import { rethrowRedacted } from "./url-redaction";

export const NAVIGATION_NETWORK_ERROR = "navigation_network_error";

/** Chromium network errors that mean the request never reached the meeting platform. */
const NETWORK_ERROR =
  /net::(ERR_NAME_NOT_RESOLVED|ERR_NAME_RESOLUTION_FAILED|ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_ADDRESS_UNREACHABLE|ERR_CONNECTION_(?:RESET|REFUSED|CLOSED|TIMED_OUT)|ERR_SOCKET_NOT_CONNECTED|ERR_TIMED_OUT)\b/;

/** The wait before each further try: about 17 s in all. */
export const NAVIGATION_RETRY_DELAYS_MS: readonly number[] = [2000, 5000, 10000];

/** The `net::ERR_…` code of a navigation error the network caused, or null. */
export function networkErrorCode(error: unknown): string | null {
  const m = NETWORK_ERROR.exec(error instanceof Error ? error.message : String(error ?? ""));
  return m ? `net::${m[1]}` : null;
}

/** `page.goto(url, options)` with the network retry. `sleep` is injectable for tests. */
export async function gotoMeetingPage(
  page: Pick<Page, "goto">,
  url: string,
  options: Parameters<Page["goto"]>[1],
  delaysMs: readonly number[] = NAVIGATION_RETRY_DELAYS_MS,
  sleep: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
): Promise<void> {
  for (let attempt = 1; ; attempt++) {
    try {
      await page.goto(url, options);
      return;
    } catch (error) {
      const code = networkErrorCode(error);
      if (!code) rethrowRedacted(error);
      if (attempt > delaysMs.length) {
        // join_failure: the bot never reached the meeting. No URL in the message.
        throw new AdmissionError("join_failure",
          `${NAVIGATION_NETWORK_ERROR}: ${code} on ${attempt} of ${attempt} navigations to the meeting page; the bot never reached the meeting`);
      }
      log(`🔁 ${code} on navigation ${attempt} to the meeting page; trying again in ${delaysMs[attempt - 1] / 1000} s`);
      await sleep(delaysMs[attempt - 1]);
    }
  }
}
