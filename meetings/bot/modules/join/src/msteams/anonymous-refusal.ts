/**
 * Teams refusing an anonymous guest because the meeting requires a verified one.
 *
 * With anonymous join switched off by the organizer, Teams answers the join with 403 (`ccSubCode 5761`)
 * and leaves its "Join now" button on screen. The admission wait reads that button as the lobby, so the
 * bot waited its whole budget although nobody was ever asked to admit it. The page says so only in its
 * console, so the refusal is latched there from before the navigation.
 */
import { Page } from "playwright";
import { log } from "../_host";
import { AdmissionError } from "../shared/admission";

/** Reason code at the head of the refusal message; join evidence reads it as a platform refusal. */
export const TEAMS_ANONYMOUS_JOIN_REFUSED = "teams_anonymous_join_refused";

const REFUSAL = /Anonymous Join is disabled|ccSubCode:\s*5761\b/i;
const refused = new WeakSet<Page>();

/** Call before navigating. */
export function watchTeamsAnonymousRefusal(page: Page): void {
  page.on?.("console", (msg) => { if (REFUSAL.test(msg.text())) refused.add(page); });
}

/** Ends an admission wait once Teams has refused the guest. */
export function throwIfTeamsAnonymousRefused(page: Page): void {
  if (!refused.has(page)) return;
  const err = new AdmissionError(
    "denial",
    `${TEAMS_ANONYMOUS_JOIN_REFUSED}: this Teams meeting does not allow anonymous guests; the host never received a request to admit the bot`,
  );
  log(`🚨 ${err.message}`);
  throw err;
}
