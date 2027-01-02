/**
 * Whether the bot reads the meeting's chat at this moment, so that somebody who writes a line there is heard.
 */
import type { Page } from '@vexa/remote-browser';
import type { Invocation } from '../config/index.js';
import { meetingFrame } from './meeting-frame.js';
import { embeddedChatReading } from './gmeet-embedded-chat.js';

/** Asks the page's own chat reader. False on a platform without one, and when the page does not answer. */
export async function isChatRead(page: Page, inv: Invocation): Promise<boolean> {
  // Google Meet with continuous chat is read from the bot side (gmeet-embedded-chat.ts).
  const embedded = inv.platform === 'google_meet' ? embeddedChatReading(page) : null;
  if (embedded !== null) return embedded;
  try {
    return await (await meetingFrame(page, inv)).evaluate(() =>
      (globalThis as any).__vexaGmeetChat?.getState?.().reading === true);
  } catch {
    return false;
  }
}
