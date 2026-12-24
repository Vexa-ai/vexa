/**
 * Write a message into the conference chat through the conference's own `sendTextMessage`.
 */

/** Send a text message into the conference chat via the app's own API.
 *  Returns false when the API is unavailable (custom build / not joined). */
export function sendJitsiChatMessage(text: string): boolean {
  try {
    const room = (globalThis as any).APP?.conference?._room;
    if (room?.sendTextMessage) { room.sendTextMessage(text); return true; }
    return false;
  } catch {
    return false;
  }
}
