/**
 * Which kind of session a launch is.
 *
 * | Launch | Kind | Audio comes from |
 * |---|---|---|
 * | `voice_note` | voice note | a redis stream |
 * | `vexa_call` | call | a LiveKit room's tracks |
 * | a worker entry's own backend takes it | backend meeting | that backend |
 * | anything else | browser meeting | the meeting page |
 */
import type { Invocation } from '../config/index.js';
import type { MeetingBackendFactory } from './meeting-backend.js';
import type { SessionParts, WiredSession } from './session.js';
import { wireVoiceNote } from './voice-note.js';
import { wireCall } from './call.js';
import { wireBackendMeeting } from './backend-meeting.js';
import { wireBrowserMeeting } from './browser-meeting.js';

export async function wireSession(
  inv: Invocation,
  env: NodeJS.ProcessEnv,
  parts: SessionParts,
  backendFor?: MeetingBackendFactory,
): Promise<WiredSession> {
  if (inv.platform === 'voice_note' && inv.voiceNote) return wireVoiceNote(inv, inv.voiceNote, parts);
  if (inv.platform === 'vexa_call' && inv.call) return wireCall(inv, inv.call, parts);
  const backend = backendFor?.(inv);
  if (backend) {
    if (inv.participantAudio) console.error('[bot] participant audio: not sent, this worker joins the meeting without the page');
    return wireBackendMeeting(inv, env, parts, backend);
  }
  return wireBrowserMeeting(inv, env, parts);
}
