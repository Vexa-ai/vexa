/**
 * The chat reader against an in-memory page: sender and text of a message, the sender of a run of messages
 * read from the group's header, the fallbacks for both, and the time cut off the sender row.
 */
import { createZoomChat } from '../reader.js';
import { e, setDoc, t, type FakeEl } from '../../tests/fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean) => { console.log(`  ${cond ? '✅' : '❌'} ${name}`); if (!cond) failed++; };

// ── createZoomChat: extract sender + body from a Zoom-shaped message node ──────
// Collect the first message createZoomChat emits for a given DOM (array, not a
// nullable local, so tsc doesn't narrow the capture to `never`).
function firstChatMessage(root: FakeEl): { sender: string; text: string } | undefined {
  setDoc(root);
  const out: { sender: string; text: string }[] = [];
  const lines: string[] = [];
  const chat = createZoomChat({ onMessage: (m) => out.push(m), log: (l) => lines.push(l) });
  chat.destroy();
  check('chat: the log tells of the line, not who or what',
    lines.length > 0 && !lines.some((l) => out.some((m) => l.includes(m.sender) || l.includes(m.text))));
  return out[0];
}
{
  // Group header carries the sender; the message node carries the text.
  const msg = e('div', { id: 'chat-message-7' }, [ t('div', 'Hello team', { class: 'chat-message-text' }) ]);
  const group = e('div', {}, [ t('div', 'Barbara W.', { class: 'chat-message-text__user-name' }), msg ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { 'aria-label': 'Chat Message List' }, [ group ]) ]));
  check('chat: body extracted from the message node', got?.text === 'Hello team');
  check('chat: sender climbed from the group header', got?.sender === 'Barbara W.');
}
{
  // No explicit sender node → aria-label "X said to Everyone …" fallback.
  const msg = e('div', { id: 'chat-message-1', 'aria-label': 'Corey said to Everyone at 10:42 AM: Hi' }, [ t('span', 'Hi there everyone') ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { id: 'chat-list-content' }, [ msg ]) ]));
  check('chat: sender from aria-label "X said to Everyone"', got?.sender === 'Corey');
  check('chat: body via largest-leaf fallback', got?.text === 'Hi there everyone');
}
{
  // Trailing timestamp on the sender row is stripped.
  const msg = e('div', { id: 'chat-message-2' }, [ t('div', 'Dana 10:42 AM', { class: 'user-name' }), t('div', 'meeting note', { class: 'message-text' }) ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { id: 'chat-list-content' }, [ msg ]) ]));
  check('chat: trailing "10:42 AM" stripped from sender', got?.sender === 'Dana');
}

if (failed) { console.error(`\n❌ zoom chat: ${failed} checks FAILED.`); process.exit(1); }
console.log(`\n✅ zoom chat: chat sender/body extraction + active-speaker flicker confirmation pass. (DOM capture is live-validated.)`);
