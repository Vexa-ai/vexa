/**
 * The lobby as a signed-in Google account: no name to type, one button to press.
 *
 * A profile that turns out to be signed out fails here, typed, and never joins as a guest instead.
 */
import { Page } from "playwright";
import { AdmissionError } from "../shared/admission";
import { log } from "../_host";
import { checkpoint } from "../shared/checkpoint";
import { googleSignedOutLobbyProbeSelectors, googleAuthJoinCtaSelectors } from "./selectors";
import type { LobbyInput } from "./lobby-input";
import { throwIfGoogleMeetingNotFound } from "./not-found";
import { muteInLobby } from "./guest-lobby";
import { waitForLobbyCta } from "./lobby-wait";
import { noteLobbyCta } from "./refusal";

/** Thrown when authenticated mode detects a signed-out browser profile. Extends AdmissionError so
 *  the JoinDriver's single `instanceof` catch maps the typed `auth_session_missing` outcome to a
 *  PERMANENT completion reason instead of re-raising into a transient (retried) join_failure. */
export class AuthSessionError extends AdmissionError {
  constructor(message: string) {
    super("auth_session_missing", message);
    this.name = "AuthSessionError";
  }
}

/**
 * Signed-out guard probe (authenticated mode): a guest lobby renders a name
 * input; a signed-in lobby never does, in any locale. Structural
 * (jsname/attribute) selectors carry the detection so it cannot fail open on a
 * non-English lobby. A probe error on one selector never breaks the guard —
 * the remaining selectors still get their chance.
 */
export async function isGoogleSignedOutLobby(page: Page): Promise<boolean> {
  for (const sel of googleSignedOutLobbyProbeSelectors) {
    try {
      if (await page.locator(sel).first().isVisible()) return true;
    } catch { /* try the next probe selector */ }
  }
  return false;
}

/** The signed-in lobby needs time to finish rendering after the page loads. */
const LOBBY_SETTLE_MS = 5000;
/** How long «Join now», «Switch here» or «Ask to join» may take to appear. */
const JOIN_BUTTON_TIMEOUT_MS = 30000;

/**
 * Pass the signed-in lobby and press its button. `refused(stage)` is the guard the wait runs before
 * every poll.
 */
export async function passSignedInLobby(
  page: Page,
  meetingUrl: string,
  input: LobbyInput,
  refused: (stage: string) => () => Promise<void>
): Promise<void> {
  // Authenticated flow: browser is logged into Google, skip name input
  log("Authenticated mode: skipping name input (using Google account identity)");

  // Wait for the lobby to fully load (SPA needs time after domcontentloaded)
  log("Waiting for lobby to load...");
  await page.waitForTimeout(LOBBY_SETTLE_MS);

  // Diagnostic screenshot to see what the lobby shows
  await checkpoint(page, "auth-lobby");
  await throwIfGoogleMeetingNotFound(page, meetingUrl, "authenticated lobby");

  await muteInLobby(page, input, 3000);

  // Authenticated lobby: one primary CTA — "Join now" (standard join),
  // "Switch here" (same account already in the call) or "Ask to join"
  // (host approval required) — or any localized equivalent. The CTA is
  // located by the ordered selector list (googleAuthJoinCtaSelectors, exact
  // text first now the UI locale is pinned — #856). The structural scan runs
  // diagnostic-only and never clicks; waitForLobbyCta fails LOUD (screenshot +
  // selector list + observed locale) if no CTA appears.
  const { handle: ctaHandle, selector: ctaSelector } = await waitForLobbyCta(
    page,
    googleAuthJoinCtaSelectors,
    JOIN_BUTTON_TIMEOUT_MS,
    "authenticated join CTA",
    refused("lobby, authenticated join CTA")
  );
  noteLobbyCta(page, ctaSelector);

  // Signed-out guard: a guest lobby (name input rendered) means the persisted
  // browser profile is signed out — fail closed with a typed error instead of
  // silently joining as an anonymous guest. The probe is structural, so the
  // guard holds on non-English lobbies too. A signed-in account that is
  // merely not pre-admitted shows no name input and proceeds to knock.
  if (await isGoogleSignedOutLobby(page)) {
    await checkpoint(page, "auth-signed-out");
    throw new AuthSessionError(
      "Browser profile signed out — cannot authenticate with Google. Re-authenticate the profile and retry."
    );
  }

  await input.click(ctaHandle, "authenticated_join");
  log(`Bot clicked the authenticated join CTA (via ${ctaSelector}).`);

  await checkpoint(page, "0-after-join-now");
}
