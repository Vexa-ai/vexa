/**
 * How the bot presses and types in the lobby: through real pointer and keyboard events when it can,
 * through the browser's own click and fill when it cannot.
 *
 * Meet ignores browser-made input (untrusted events, no pointer movement), so Google Meet defaults to
 * the humanized path. A humanized press that fails falls back to the browser's, once, with the reason
 * logged.
 */
import { ElementHandle, Page } from "playwright";
import { BotConfig, log } from "../_host";
import { checkpoint } from "../shared/checkpoint";
import { HumanizedInteractor } from "./humanized/interactor";
import { MOCAP_LIBRARY } from "./humanized/mocap-data";

// Google Meet now blocks browser-synthetic input (Playwright/CDP clicks have
// isTrusted=false and no real pointer movement). "humanized" mode routes join
// interactions through real OS-level XTEST input along recorded-style mouse
// trajectories. Default it on for Google Meet; allow explicit override/opt-out.
export function resolveUiInteractionMode(botConfig: BotConfig): "humanized" | "synthetic" {
  if (botConfig.uiInteractionMode) return botConfig.uiInteractionMode;
  return botConfig.platform === "google_meet" ? "humanized" : "synthetic";
}

/** How long the browser's own click on a toggle may wait for the toggle to be uncovered. */
const TOGGLE_CLICK_MS = 1000;

/** What the join flow does to a lobby control. `label` names the control in the log. */
export interface LobbyInput {
  click(handle: ElementHandle<Element>, label: string): Promise<void>;
  /** One short press on a control the join can do without. The caller reads what it did. */
  toggle(handle: ElementHandle<Element>, label: string): Promise<void>;
  fill(handle: ElementHandle<Element>, selector: string, text: string, label: string): Promise<void>;
}

/**
 * The input for this join. Humanized when the mode asks for it and the display and xdotool are
 * there; otherwise the browser's own, with a warning when humanized was asked for and is missing.
 */
export async function openLobbyInput(page: Page, botConfig: BotConfig): Promise<LobbyInput> {
  const uiMode = resolveUiInteractionMode(botConfig);
  let humanizer: HumanizedInteractor | null = null;
  if (uiMode === "humanized") {
    humanizer = new HumanizedInteractor(MOCAP_LIBRARY, {
      log,
      onMissScreenshot: async (p, reason) => {
        await checkpoint(p, "humanized-click-miss");
        log(`Humanized click abandoned as off-target — ${reason}`);
      },
    });
    if (!(await humanizer.available())) {
      log("WARNING: humanized UI mode requested but xdotool/X display is unavailable — falling back to synthetic input. Install xdotool+xclip in the bot image.");
      humanizer = null;
    } else {
      log("Humanized UI interaction mode active (OS-level XTEST input).");
    }
  }

  // Click a resolved element handle via humanized motion, falling back to a
  // synthetic handle click if humanized interaction is off or errors.
  const click = async (handle: ElementHandle<Element>, label: string): Promise<void> => {
    if (humanizer) {
      try {
        await humanizer.navigateAndClick(page, handle);
        return;
      } catch (e) {
        log(`Humanized click failed for '${label}' (${e}); falling back to synthetic click.`);
      }
    }
    await handle.click();
  };

  // One humanized try, or one short browser click. Either refuses a toggle that a Meet notice covers;
  // the click event is then sent to the element itself, which needs no free point on the screen.
  const toggle = async (handle: ElementHandle<Element>, label: string): Promise<void> => {
    try {
      if (humanizer) await humanizer.navigateAndClick(page, handle, true);
      else await handle.click({ timeout: TOGGLE_CLICK_MS });
    } catch (e) {
      log(`Click failed for '${label}' (${e}); sending the click event to the element.`);
      await handle.dispatchEvent("click");
    }
  };

  // Fill a text field via humanized click+paste, falling back to page.fill.
  const fill = async (
    handle: ElementHandle<Element>,
    selector: string,
    text: string,
    label: string
  ): Promise<void> => {
    if (humanizer) {
      try {
        await humanizer.fillField(page, handle, text);
        return;
      } catch (e) {
        log(`Humanized fill failed for '${label}' (${e}); falling back to page.fill.`);
      }
    }
    await page.fill(selector, text);
  };

  return { click, toggle, fill };
}
