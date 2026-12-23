/**
 * The pictures the Google Meet join takes on its way in, for reading a failed join afterwards.
 *
 * Best effort: a picture that cannot be taken or written (a read-only root filesystem, a full disk, a
 * page that will not paint) is logged and the join goes on.
 */
import { Page } from "playwright";
import { log } from "../_host";

/** Where the pictures go: `VEXA_SCREENSHOT_DIR`, else the bot image's folder. */
export const SCREENSHOT_DIR = process.env.VEXA_SCREENSHOT_DIR || "/app/storage/screenshots";

export async function checkpoint(page: Page, name: string): Promise<void> {
  try {
    await page.screenshot({ path: `${SCREENSHOT_DIR}/bot-checkpoint-${name}.png`, fullPage: true, timeout: 10_000 });
    log(`📸 Screenshot taken: ${name}`);
  } catch (e: any) {
    log(`📸 Screenshot not taken: ${name} (${String(e?.message || e).split("\n")[0]})`);
  }
}
