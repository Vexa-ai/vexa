/**
 * Writing in Zoom's chat against an in-memory page: a line goes out only when it goes to everyone, a line counts only
 * once it shows, and each reason a line did not go out is told apart.
 */
import { awaitZoomChatLanded, confirmZoomChatSend, prepareZoomChatSend, sendZoomChatMessage } from '../send.js';
import { claimZoomChatSent } from '../own-lines.js';
import { e, setDoc, t, type FakeEl } from '../../tests/fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean, detail: unknown = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!cond) failed++;
};
const g = globalThis as any;

interface Page {
  panel?: 'open' | 'closed' | 'none';
  /** `null`: the open panel has no field to write in. */
  field?: 'rich' | 'textarea' | 'unnamed' | null;
  to?: string;
  isPrivate?: boolean;
  offered?: string[];
  /** Whether a sent line shows. */
  shows?: boolean;
  /** The field keeps only this many characters. */
  room?: number;
  sendButton?: 'on' | 'off' | 'none';
}

function chatPage({ panel = 'open', field = 'rich', to = 'Everyone', isPrivate = false, offered = [], shows = true, room = Infinity, sendButton = 'on' }: Page = {}) {
  const list = e('div', { class: 'chat-container__chat-list' });
  const editor = field === null ? null : field === 'textarea' ? e('textarea', { class: 'chat-box__chat-textarea' })
    : e('div', { contenteditable: 'true', ...(field === 'rich' ? { class: 'tiptap ProseMirror' } : {}) });
  const button = e('button', { class: 'chat-rtf-box__send', 'aria-label': 'send' });
  const label = t('span', to, { class: 'chat-receiver-list__label' });
  const receiver = e('button', { id: 'chatReceiverMenu' }, [label]);
  const control = e('div', { class: 'chat-container__chat-control' }, [receiver]);
  if (isPrivate) control.append(t('span', '(Direct Message)', { class: 'chat-receiver-list__privately-chat' }));
  const chat = e('div', { class: 'chat-container' }, [list, control, ...(editor ? [e('div', {}, [editor])] : []), ...(sendButton === 'none' ? [] : [button])]);
  const toggle = e('button', { class: 'footer-button-base__button', 'aria-label': 'open the chat panel' });
  const body = e('body', {}, [panel === 'none' ? e('button', { class: 'footer-button-base__button', 'aria-label': 'mute' }) : toggle]);
  const open = (): void => { toggle.attrs['aria-label'] = 'close the chat panel'; body.append(chat); };
  if (panel === 'open') open();
  toggle.onclick = open;

  const went: string[] = [];
  const draft = (): string => (field === 'textarea' ? (editor as any).value ?? '' : editor?.textContent ?? '');
  const showLine = (text: string, id?: string, own = false): void => {
    list.append(e('div', { class: 'chat-item-container', ...(id ? { 'data-id': id } : {}) }, [
      e('div', { class: 'new-chat-message__container' }, [e('div', { class: `new-chat-message__text-box${own ? ' new-chat-message__text-box--self' : ''}` }, [t('div', text, { class: 'chat-rtf-box__display' })])]),
    ]));
  };
  const put = (text: string): void => {
    if (!editor) return;
    if (field === 'textarea') (editor as any).value = text;
    else editor.ownText = text;
    if (sendButton !== 'off') button.attrs.class = text ? 'chat-rtf-box__send' : 'chat-rtf-box__send chat-rtf-box__send--disabled';
  };
  put('');
  if (sendButton === 'off') button.attrs.class = 'chat-rtf-box__send chat-rtf-box__send--disabled';
  const go = (how: string): void => {
    went.push(`${how} to ${label.ownText}: ${draft()}`);
    if (shows) showLine(draft());
    put('');
  };
  button.onclick = () => go('click');
  if (editor) editor.onkey = (key) => { if (key === 'Enter') go('Enter'); };
  receiver.onclick = () => {
    if (!offered.length || control.querySelector('.chat-receiver-list')) return;
    control.append(e('div', { class: 'chat-receiver-list' }, offered.map((name) => {
      const item = t('a', name, { class: 'chat-receiver-list__menu-item', role: 'menuitemradio' });
      item.onclick = () => {
        label.ownText = name;
        control.kids = [receiver];
      };
      return item;
    })));
  };
  setDoc(body);
  g.document.getSelection = () => ({ selectAllChildren() { /* the whole field is replaced below */ } });
  g.document.execCommand = (what: string, _ui: boolean, text: string) => { put(what === 'insertText' ? text.slice(0, room) : ''); return true; };
  return { list, body, label, control, went, draft, put, showLine, button, editor: editor as FakeEl };
}

const quick = { waitMs: 50, landWaitMs: 100 };
const logged: string[] = [];
const send = (text: string) => sendZoomChatMessage(text, { ...quick, log: (m) => logged.push(m) });

{
  const p = chatPage();
  const r = await send('Taking notes.');
  check('a line goes to everyone, by the send button, and shows', r.ok && p.went.join() === 'click to Everyone: Taking notes.', [r, p.went]);
}
{
  const p = chatPage({ panel: 'closed', field: 'textarea' });
  const r = await send('Taking notes.');
  check('a closed panel is opened, and a plain text field is filled', r.ok && p.went.length === 1, [r, p.went]);
}
{
  const p = chatPage({ field: 'unnamed' });
  const r = await send('hi');
  check('a field under no known name is found beside the message list', r.ok && p.went.length === 1, r);
}
for (const sendButton of ['none', 'off'] as const) {
  const p = chatPage({ sendButton });
  const r = await send('hi');
  check(`send button ${sendButton}: Enter sends`, r.ok && p.went.join() === 'Enter to Everyone: hi', [r, p.went]);
}
{
  const p = chatPage({ to: 'Ada', isPrivate: true, offered: ['Everyone', 'Ada', 'Bo'] });
  const r = await send('hi');
  check('one person is chosen: everyone is chosen first', r.ok && p.went.join() === 'click to Everyone: hi', [r, p.went]);
}
for (const [what, page] of [
  ['one person is chosen and everyone is not offered', { to: 'Ada', offered: ['Ada', 'Bo'] }],
  ['one person is chosen and there is no choice', { to: 'Ada' }],
  ['a person who calls themselves Everyone is chosen', { to: 'Everyone', isPrivate: true }],
  ['a recipient in words nobody knows', { to: 'Hosts and panelists' }],
  ['the open chat has no field', { field: null }],
  ['the footer has no chat button', { panel: 'none' as const }],
] as Array<[string, Page]>) {
  const p = chatPage(page);
  const r = await send('hi');
  check(`${what}: nothing is sent, chat_restricted`, !r.ok && r.reason === 'chat_restricted' && !p.went.length, [r, p.went]);
}
{
  const p = chatPage();
  p.control.kids = [];
  const r = await send('hi');
  check('no control says whom it goes to: nothing is sent', !r.ok && r.reason === 'chat_restricted' && !p.went.length, r);
}
{
  setDoc(e('body'));
  const r = await send('hi');
  check('a page without any chat: no_composer', !r.ok && r.reason === 'no_composer', r);
}
{
  const p = chatPage({ room: 5 });
  const r = await send('longer than the field takes');
  check('a cut text is not sent, and the field is left empty', !r.ok && r.reason === 'not_typed' && !p.went.length && p.draft() === '', [r, p.draft()]);
}
{
  const p = chatPage({ shows: false });
  p.showLine('hi');
  const r = await send('hi');
  check('a line that never shows did not land, whatever stood there before', !r.ok && r.reason === 'not_landed' && p.went.length === 1, r);
}
{
  const p = chatPage();
  const r = await send('  ');
  check('a blank text is not sent', !r.ok && r.reason === 'empty_text' && !p.went.length, r);
}

// ── prepared here, typed from outside ──────────────────────────────────────────
{
  const p = chatPage();
  p.showLine('hi', 'old');
  const ready = await prepareZoomChatSend('hi', quick);
  check('prepared: the field and the button are marked, and the same line from before is counted',
    ready.composer !== null && ready.send !== null && ready.before === 1
      && p.editor.getAttribute('data-vexa-chat-composer') === '1' && p.button.getAttribute('data-vexa-chat-send') === '1', ready);
  p.put('hi');
  check('confirmed: it may go', await confirmZoomChatSend('hi') === null);
  check('and it is remembered as our own', claimZoomChatSent('hi'));
  p.list.kids = [];
  p.showLine('hi', 'new');
  check('landed: told by its id when the list let go of the earlier one', await awaitZoomChatLanded('hi', ready.before, 50));
  p.put('hi');
  p.label.ownText = 'Ada';
  check('confirmed: not when the recipient changed meanwhile', await confirmZoomChatSend('hi') === 'chat_restricted');
  p.put('something else');
  check('confirmed: not when the field holds something else', await confirmZoomChatSend('hi') === 'not_typed');
}
// ── somebody else writes the same words while the bot's line has not shown ──
{
  const p = chatPage();
  p.showLine('earlier line of ours', 'o1', true);
  const ready = await prepareZoomChatSend('hi', quick);
  p.showLine('hi', 'x1');
  check('landed: not by another person\'s line with the same words', !await awaitZoomChatLanded('hi', ready.before, 50));
  p.showLine('hi', 'o2', true);
  check('landed: by the line the page marks as ours', await awaitZoomChatLanded('hi', ready.before, 50));
}
check('log: no name and no text', !/Taking notes|Ada|Bo\b|\bhi\b|longer than/.test(logged.join('\n')), logged);

if (failed) { console.error(`\n❌ zoom chat send: ${failed} failed`); process.exit(1); }
console.log('\n✅ zoom chat send: all passed');
process.exit(0);
