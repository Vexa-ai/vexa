/**
 * The frame a meeting really runs in.
 */
import type { Page } from '@vexa/remote-browser';
import { resolveConferenceFrame, telemostCallFrame } from '@vexa/join';
import type { Invocation } from '../config/index.js';

/** Where the meeting's media, controls and chat are. Jitsi may be embedded in an <iframe>, which the
 *  page's own evaluate() does not reach. Telemost renders the call, its WebRTC peers and the
 *  participants' <audio> elements in a same-origin iframe inside the messenger shell. Every other
 *  platform is the page itself. The `exposeFunction` bindings and the init scripts reach every frame. */
export async function meetingFrame(page: Page, inv: Invocation): Promise<Page> {
  if (inv.platform === 'jitsi') return await resolveConferenceFrame(page);
  if (inv.platform === 'telemost') return telemostCallFrame(page as any) as unknown as Page;
  return page;
}
