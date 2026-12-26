/**
 * The frame a meeting really runs in.
 */
import type { Page } from '@vexa/remote-browser';
import { resolveConferenceFrame } from '@vexa/join';
import type { Invocation } from '../config/index.js';

/** Where the meeting's media, controls and chat are. Jitsi may be embedded in an <iframe>, which the
 *  page's own evaluate() does not reach. Every other platform is the page itself. The `exposeFunction`
 *  bindings and the init scripts reach every frame. */
export async function meetingFrame(page: Page, inv: Invocation): Promise<Page> {
  if (inv.platform === 'jitsi') return await resolveConferenceFrame(page);
  return page;
}
