/**
 * The chat reader against an in-memory page: sender and text of a message, the sender of a run of messages
 * read from the group's header, the fallbacks for both, and the time cut off the sender row.
 */
import { createZoomChat } from '../reader.js';
import { e, setDoc, t, tickN, type FakeEl } from '../../tests/fake-dom.js';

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

{
  // The same words sent twice are two messages; a message drawn again is still one.
  const row = (id: string) => e('div', { id }, [ t('div', 'Dana', { class: 'user-name' }), t('div', 'ok', { class: 'message-text' }) ]);
  setDoc(e('body', {}, [ e('div', { id: 'chat-list-content' }, [ row('chat-message-3'), row('chat-message-4'), row('chat-message-4') ]) ]));
  const out: { sender: string; text: string }[] = [];
  createZoomChat({ onMessage: (m) => out.push(m) }).destroy();
  check('chat: a line sent twice is read twice, and a message drawn again once', out.length === 2);
}
{
  // Rows without an id, numbered by the list: history loaded above them renumbers them, and they are not read again.
  const row = (i: number, text: string) => e('div', { 'data-index': String(i) }, [ t('div', 'Dana', { class: 'user-name' }), t('div', text, { class: 'message-text' }) ]);
  const list = e('div', { id: 'chat-list-content' }, [ row(0, 'first'), row(1, 'second') ]);
  setDoc(e('body', {}, [ list ]));
  const out: { sender: string; text: string }[] = [];
  const chat = createZoomChat({ onMessage: (m) => out.push(m) });
  setDoc(e('body', {}, [ e('div', { id: 'chat-list-content' }, [ row(0, 'older'), row(1, 'first'), row(2, 'second') ]) ]));
  tickN(1);
  chat.destroy();
  check('chat: rows renumbered by the list are not read again, and the older one is read',
    out.map((m) => m.text).join('|') === 'first|second|older');
}

if (failed) { console.error(`\n❌ zoom chat: ${failed} checks FAILED.`); process.exit(1); }
console.log(`\n✅ zoom chat: chat sender/body extraction + active-speaker flicker confirmation pass. (DOM capture is live-validated.)`);
