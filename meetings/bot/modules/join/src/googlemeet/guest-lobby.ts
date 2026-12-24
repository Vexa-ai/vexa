/**
 * The lobby as a guest: get to the name field, type the bot's name, mute, ask to join.
 *
 * The bot never knocks as «Anonymous»: the field must hold its name before any join click.
 */
import { Page, ElementHandle } from "playwright";
import { log, joinPolicy } from "../_host";
import { checkpoint } from "../shared/checkpoint";
import {
  googleContinueAsGuestSelectors, googleNameInputSelectors, googleJoinButtonSelectors,
  googleMicrophoneButtonSelectors, googleCameraButtonSelectors,
} from "./selectors";
import { firstVisibleSelector, waitForAnySelector, waitForLobbyCta } from "./lobby-wait";
import type { LobbyInput } from "./lobby-input";
import { noteLobbyCta } from "./refusal";

/** One knock's guest-step state: «Continue as guest» is pressed at most once per knock. */
export interface GuestStepKnock { pressed: boolean }

/** Press «Continue as guest» when, and only when, the guest step is on screen, at most once per knock.
 *  Each knock (each joinGoogleMeeting call) passes its own GuestStepKnock, so a re-knock on the same
 *  Page gets its own press. */
export async function pressContinueAsGuestIfPresent(
  page: Page,
  click: (handle: ElementHandle<Element>, label: string) => Promise<void>,
  knock: GuestStepKnock
): Promise<boolean> {
  if (knock.pressed) return false;
  const hit = await firstVisibleSelector(page, googleContinueAsGuestSelectors);
  if (!hit) return false;
  knock.pressed = true;
  try {
    await click(hit.handle, "continue_as_guest");
  } catch (e) {
    // A failed press must not change how the join ends: the wait carries on to its normal
    // 120 s «Could not locate name input» miss (which monitoring counts and which records the labels).
    log(`«Continue as guest» press failed (${e instanceof Error ? e.message.slice(0, 120) : "unknown"}); continuing the name-field wait.`);
    return false;
  }
  log(`Pressed «Continue as guest» on the pre-join guest step (via ${hit.selector}).`);
  return true;
}

/** Reason code a guest join fails with when Meet's name field will not hold the bot's name. */
export const GOOGLE_NAME_NOT_SET = "google_meet_name_not_set";

/**
 * The guest name field holds `botName` (trimmed), or one refill makes it hold it; otherwise a typed
 * failure BEFORE any join click, so the bot never knocks as «Anonymous». `read`/`refill` are injected
 * (the page's input value and a plain `page.fill`) so this is testable without a browser.
 */
export async function ensureGuestName(
  read: () => Promise<string>,
  refill: () => Promise<void>,
  botName: string,
): Promise<void> {
  const want = (botName || "").trim();
  if (!want) throw new Error(`${GOOGLE_NAME_NOT_SET}: the bot has no name to type`);
  if ((await read()).trim() === want) return;
  log(`Name field does not hold the bot name after the fill; refilling once.`);
  await refill().catch(() => { /* the read below decides */ });
  const got = (await read()).trim();
  if (got === want) return;
  throw new Error(`${GOOGLE_NAME_NOT_SET}: the name field held ${got ? `"${got.slice(0, 40)}"` : "nothing"} after two fills; the bot did not knock as Anonymous`);
}

/**
 * Pass the guest lobby and press the join button. `refused(stage)` is the guard each wait runs
 * before every poll; it throws when Meet has refused the join.
 */
export async function passGuestLobby(
  page: Page,
  botName: string,
  input: LobbyInput,
  refused: (stage: string) => () => Promise<void>
): Promise<void> {
  // Anonymous flow: enter bot name and ask to join
  log("Attempting to find name input field...");

  const refusedAtName = refused("lobby, name input");
  const guestStep: GuestStepKnock = { pressed: false };
  const { handle: nameHandle, selector: nameFieldSelector } = await waitForAnySelector(
    page,
    googleNameInputSelectors,
    joinPolicy().google_meet.nameInputTimeoutMs,
    "name input",
    async () => {
      await refusedAtName();
      await pressContinueAsGuestIfPresent(page, input.click, guestStep);
    },
    true
  );
  log("Name input field found.");

  await checkpoint(page, "0-name-field-found");

  await input.fill(nameHandle!, nameFieldSelector, botName, "name");
  // Never knock as «Anonymous» (seen: a guest bot with a name showed as Anonymous):
  // the field must hold the bot's name before any join click; one plain refill, then a typed failure
  // before the lobby, which meeting-api answers with its guest_prelobby_failure policy.
  await ensureGuestName(
    async () => (await nameHandle!.inputValue().catch(() => "")) || "",
    async () => { await page.fill(nameFieldSelector, botName); },
    botName,
  );

  await muteInLobby(page, input, 1000);

  const { handle: joinHandle, selector: joinSelector } = await waitForLobbyCta(
    page,
    googleJoinButtonSelectors,
    joinPolicy().google_meet.joinButtonTimeoutMs,
    "join button",
    refused("lobby, join button")
  );
  noteLobbyCta(page, joinSelector);
  await input.click(joinHandle!, "ask_to_join");
  log(`${botName} joined the Google Meet Meeting.`);

  await checkpoint(page, "0-after-ask-to-join");
}

/** How long a pressed toggle gets to show that it is off. */
const TOGGLE_SETTLE_MS = 1000;

/**
 * Switch off the microphone and the camera when the lobby shows their toggles; absent is fine, and so
 * is a toggle that stays on: the join goes on, with a warning when it is the microphone.
 */
export async function muteInLobby(page: Page, input: LobbyInput, timeoutMs: number): Promise<void> {
  // Meet labels a toggle by what it does next, so "Turn off ..." is gone once the device is off.
  const switchOff = async (selector: string, label: string): Promise<"off" | "absent" | "on"> => {
    const handle = await page.waitForSelector(selector, { timeout: timeoutMs }).catch(() => null);
    if (!handle) return "absent";
    try {
      await input.toggle(handle, label);
      await page.waitForSelector(selector, { state: "hidden", timeout: TOGGLE_SETTLE_MS });
      return "off";
    } catch {
      return "on";
    }
  };

  const mic = await switchOff(googleMicrophoneButtonSelectors[0], "microphone");
  log({ off: "Microphone muted.", absent: "Microphone already muted or not found.", on: "Microphone still shows on after the press." }[mic]);

  const camera = await switchOff(googleCameraButtonSelectors[0], "camera");
  log({ off: "Camera turned off.", absent: "Camera already off or not found.", on: "Camera still shows on after the press." }[camera]);

  if (await firstVisibleSelector(page, [googleMicrophoneButtonSelectors[0]])) log("WARNING: the bot asks to join with its microphone on.");
}
