/**
 * Routes the commands the bot carries out inside the meeting to what carries them out, and answers the
 * ones it cannot. `leave` is not here: it belongs to the orchestrator.
 *
 * | Act | Goes to | Answered |
 * |---|---|---|
 * | `speak` | `speak.speak(text, voice, id)` | only where the bot has no voice (`cannot`): `not_supported` |
 * | `speak_audio` | `speak.speakAudio(audioBase64, id)` | where the bot has no voice, or the audio is only a `url`: `not_supported` |
 * | `speak_stop` | `speak.stop()` | no |
 * | `chat_send` | `chat.send(text)` (not gated on the voice agent: a text act) | with an `id`: posted, or the reason it was not. Without one, only `not_supported`, on a platform with no chat sender |
 * | `reconfigure` | nothing here: the transcription language handles it | only where no lane reads the language (`cannot`): `not_supported` |
 * | the rest (`UNSUPPORTED_ACTS`) | nothing: no bot carries them out | `not_supported` |
 *
 * Pure: the controllers are injected, so the routing is provable without a browser.
 */
import type { Act, ActAction } from '../config/contracts.js';
import type { ChatSendResult } from '../capture/bridge.js';
import type { ActReport, ChatSendReport } from './ports.js';

export interface ActControllers {
  speak: {
    speak(text: string, voice?: string, id?: string): Promise<void>;
    speakAudio(audioBase64: string, id?: string): Promise<void>;
    stop(): Promise<void>;
  };
  chat: { send(text: string): Promise<ChatSendResult> };
  /** Where a chat send that carried an `id` reports its outcome. */
  report?: (r: ChatSendReport) => Promise<void>;
  /** Where an act this bot cannot carry out is answered. */
  answer?: (r: ActReport) => Promise<void>;
  /** The acts this bot cannot carry out, beside the ones no bot can. They reach no controller. */
  cannot?: readonly ActAction[];
}

/** The acts acts.v1 allows and no bot carries out. */
export const UNSUPPORTED_ACTS: ReadonlySet<ActAction> = new Set<ActAction>([
  'chat_read', 'screen_show', 'screen_stop', 'avatar_set', 'avatar_reset',
]);

export function createActDispatch(c: ActControllers): (act: Act) => Promise<void> {
  const report = async (r: ChatSendReport): Promise<void> => {
    if (!c.report) return;
    // Best-effort: a lost report reads as `unconfirmed` on meeting-api's side, never as a failure here.
    await c.report(r).catch((e) => console.error(`[bot] chat_send_result not reported: ${String(e)}`));
  };
  const notSupported = async (action: ActAction): Promise<void> => {
    console.error(`[bot] act_not_supported action=${action}`);
    await c.answer?.({ action, outcome: 'not_supported' })
      .catch((e) => console.error(`[bot] act_result not reported: ${String(e)}`));
  };
  return async (act) => {
    if (UNSUPPORTED_ACTS.has(act.action) || c.cannot?.includes(act.action)) return notSupported(act.action);
    // The act's id is meeting-api's request_id: every log line about the utterance carries it.
    if (act.action === 'speak') await c.speak.speak(act.text, act.voice, act.id);
    else if (act.action === 'speak_audio') {
      if (act.audioBase64) await c.speak.speakAudio(act.audioBase64, act.id);
      else await notSupported('speak_audio');   // audio named by a link: the bot fetches none
    } else if (act.action === 'speak_stop') await c.speak.stop();
    else if (act.action === 'chat_send') {
      const id = typeof act.id === 'string' && act.id ? act.id : undefined;
      if (typeof act.text !== 'string' || !act.text.trim()) {
        console.error('[bot] chat_send ignored: empty text');
        if (id) await report({ id, posted: false, reason: 'empty_text' });
        return;
      }
      const r = await c.chat.send(act.text);
      if (id) await report(r.sent ? { id, posted: true } : { id, posted: false, reason: r.reason });
      else if (!r.sent && r.reason === 'unsupported_platform') await notSupported('chat_send');
    }
  };
}
