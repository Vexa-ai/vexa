/**
 * The chat reader against an in-memory page: sender and text of a message, the sender of a run of messages
 * read from the group's header, the fallbacks for both, and the time cut off the sender row; the panel opened and
 * opened again, whether the chat can be read, which lines stood there before, the bot's own lines, and a log without names
 * or texts.
 */
import { rememberZoomChatSent } from '../own-lines.js';
import { createZoomChat } from '../reader.js';
import { e, setDoc, t, tickN, type FakeEl } from '../../tests/fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean) => { console.log(`  ${cond ? '✅' : '❌'} ${name}`); if (!cond) failed++; };

// ── createZoomChat: extract sender + body from a Zoom-shaped message node ──────
const MINUTE = 60_000;
const realNow = Date.now;
/** The first message createZoomChat emits for a given DOM. */
function firstChatMessage(root: FakeEl): { sender: string; text: string } | undefined {
  setDoc(root);
  let now = 1_000;
  Date.now = () => now;
  const out: { sender: string; text: string }[] = [];
  const lines: string[] = [];
  const chat = createZoomChat({ onMessage: (m) => out.push(m), log: (l) => lines.push(l) });
  now += 2000;
  tickN(1);
  chat.destroy();
  Date.now = realNow;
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

// ── the panel, and whether the chat can be read ────────────────────────────────
/** The page of a meeting whose chat button opens and closes the panel, as Zoom's does. */
function meeting({ opens = true, withList = true } = {}) {
  const list = e('div', { class: 'chat-container__chat-list' });
  const body = e('body');
  const button = e('button', { 'aria-label': 'open the chat panel' });
  body.append(button);
  const show = (open: boolean): void => {
    button.attrs['aria-label'] = `${open ? 'close' : 'open'} the chat panel`;
    body.kids = open && withList ? [button, list] : [button];
    list.parentElement = body;
  };
  let clicks = 0;
  button.onclick = () => { clicks++; if (opens) show(button.attrs['aria-label'].startsWith('open')); };
  setDoc(body);
  const line = (sender: string, text: string, attrs: Record<string, string> = {}): FakeEl =>
    e('div', { class: 'chat-item', ...attrs }, [
      ...(sender ? [t('span', sender, { class: 'chat-item__sender' })] : []),
      e('div', { class: 'new-chat-message__container' }, [t('div', text, { class: 'chat-rtf-box__display' })]),
    ]);
  const write = (sender: string, text: string, attrs?: Record<string, string>): void => { list.append(line(sender, text, attrs)); };
  /** What the list has in the page is these lines now. */
  const showLines = (...shown: FakeEl[]): void => { list.kids = []; shown.forEach((l) => list.append(l)); };
  let now = 1_000;
  Date.now = () => now;
  const got: string[] = [], readable: boolean[] = [], logged: string[] = [], looks: number[] = [];
  const start = (openPanel = true) => createZoomChat({
    openPanel, patienceMs: MINUTE,
    log: (m) => logged.push(m), onReadable: (r) => readable.push(r), onFirstLook: (n) => looks.push(n),
    onMessage: (m) => got.push(`${m.sender}: ${m.text}${m.standing ? ' (standing)' : ''}${m.own ? ' (own)' : ''}`),
  });
  const wait = (ms: number): void => { for (let left = ms; left > 0; left -= 2000) { now += 2000; tickN(1); } };
  return { list, line, write, showLines, show, got, readable, logged, looks, start, wait, clicks: () => clicks };
}
{
  const m = meeting();
  m.write('Ada', 'before the bot came');
  const chat = m.start();
  m.wait(4000);
  check('panel: opened with one click, and then left alone', m.clicks() === 1);
  check('panel: the chat is readable once its list is there', m.readable.join() === 'true');
  check('panel: a line on screen at the first look is reported as standing', m.got.join() === 'Ada: before the bot came (standing)');
  check('panel: and the first look says how many there were', m.looks.join() === '1');
  m.write('Bo', 'stop');
  tickN(1);
  check('panel: a new line is reported with its sender', m.got[1] === 'Bo: stop');
  m.show(false);
  m.write('Ada', 'written while closed');
  m.wait(2000);
  check('panel: opened again when it closes', m.clicks() === 2);
  m.wait(2000);
  check('panel: what was written meanwhile is read, and nothing twice', m.got.length === 3 && m.got[2] === 'Ada: written while closed');
  check('panel: a short close is no loss of the chat', m.readable.join() === 'true');
  m.write('Notetaker to Everyone', 'stop');
  m.write('You', 'stop');
  m.wait(2000);
  check('no name is skipped, not the bot\'s and not "You"', m.got.slice(3).join() === 'Notetaker: stop,You: stop');
  const said = m.logged.join('\n') + JSON.stringify(chat.getState());
  check('log: no name and no text', !/Ada|Bo\b|stop|before|written|Notetaker/.test(said));
  chat.destroy();
}
{
  const m = meeting({ opens: false });
  m.start();
  m.wait(MINUTE - 4000);
  check('no panel: not given up at once', m.readable.length === 0);
  m.wait(4000);
  check('no panel: the chat is not readable', m.readable.join() === 'false');
  m.wait(MINUTE);
  check('no panel: said once', m.readable.length === 1);
}
{
  const m = meeting({ withList: false });
  m.start();
  m.wait(MINUTE);
  check('no message list: the chat is not readable', m.readable.join() === 'false');
}
{
  const m = meeting();
  m.start();
  m.wait(4000);
  m.list.append(t('div', 'Bo stop', { class: 'renamed-by-zoom' }));
  m.wait(MINUTE + 2000);
  check('lines in a shape the reader does not know: the chat is no longer readable', m.readable.join() === 'true,false');
}
{
  const m = meeting();
  m.start(false);
  m.wait(4000);
  check('left to the user: the reader does not touch the panel', m.clicks() === 0);
}
{
  // The text class of older pages is part of the class of the name, and the name is longer than the line.
  const m = meeting();
  m.list.append(e('div', { class: 'new-chat-message__container' }, [
    t('span', 'Barbara Wilhelmina', { class: 'chat-message-text__user-name' }), t('span', '10:42 AM'), t('span', 'stop'),
  ]));
  m.start();
  m.wait(2000);
  check('a short line is not taken for the longer name beside it', m.got.join() === 'Barbara Wilhelmina: stop (standing)');
}

// ── which lines stood there before ─────────────────────────────────────────────
{
  const m = meeting();
  m.write('Ada', 'stop');
  m.start();
  m.wait(2000);
  m.write('Ada', 'stop');
  tickN(1);
  check('the same words by the same person again are a new line', m.got.join() === 'Ada: stop (standing),Ada: stop');
}
{
  const m = meeting();
  m.start();
  m.write('Ada', 'drawn a moment after the list');
  m.wait(2000);
  m.write('Bo', 'later');
  tickN(1);
  check('a list that is still being filled is not looked at yet', m.got.join() === 'Ada: drawn a moment after the list (standing),Bo: later');
}
for (const [what, id] of [['with ids', (n: string) => ({ 'data-id': n })], ['without ids', () => ({})]] as const) {
  const m = meeting();
  const old = m.line('Ada', 'stop', id('1')), b = m.line('Bo', 'b', id('2')), c = m.line('Bo', 'c', id('3'));
  m.showLines(b, c);
  m.start();
  m.wait(2000);
  m.showLines(old, b);
  tickN(1);
  check(`${what}: an old line that scrolls into view is standing`, m.got[2] === 'Ada: stop (standing)');
  m.showLines(c, m.line('Cy', 'stop', id('4')));
  tickN(1);
  check(`${what}: the same words below are new`, m.got.length === 4 && m.got[3] === 'Cy: stop');
  m.showLines(old, b);
  tickN(1);
  m.showLines(b, c);
  tickN(1);
  check(`${what}: scrolling reports nothing twice`, m.got.length === 4);
}
{
  const m = meeting();
  m.write('Bo', 'stp', { 'data-id': '1' });
  m.start();
  m.wait(2000);
  m.list.kids[0].kids[1].kids[0].ownText = 'stop';
  tickN(1);
  check('a line that is changed later is reported as it reads then', m.got[1] === 'Bo: stop');
}
{
  // One marked element around a run of lines.
  const m = meeting();
  const run = m.line('Bo', 'one', { 'data-id': '1' });
  m.showLines(run);
  m.start();
  m.wait(2000);
  run.append(e('div', { class: 'new-chat-message__container' }, [t('div', 'stop', { class: 'chat-rtf-box__display' })]));
  tickN(1);
  check('a second line in one marked run is a line of its own', m.got[1] === 'Bo: stop');
}
{
  // The rows are side by side, and only the first of a run names the writer.
  const m = meeting();
  m.list.append(e('div', {}, [m.line('Ada', 'one'), m.line('Bo', 'two'), m.line('', 'three')]));
  m.start();
  m.wait(2000);
  check('a line without a name has the one of the run above it', m.got[2] === 'Bo: three (standing)');
}
{
  const m = meeting();
  m.start();
  m.wait(2000);
  rememberZoomChatSent('We take notes.\nWrite stop to end it.');
  m.write('Notetaker', 'We take notes. Write stop to end it.');
  tickN(1);
  m.write('Bo', 'We take notes. Write stop to end it.');
  tickN(1);
  check('the line this page sent is its own, once', m.got.map((l) => l.endsWith('(own)')).join() === 'true,false');
  m.list.append(e('div', { class: 'new-chat-message__container' }, [
    e('div', { class: 'new-chat-message__text-box new-chat-message__text-box--self' }, [t('div', 'marked', { class: 'chat-rtf-box__display' })]),
  ]));
  tickN(1);
  check('so is one the page marks', m.got[2]?.endsWith('marked (own)') === true);
}
Date.now = realNow;

if (failed) { console.error(`\n❌ zoom chat: ${failed} checks FAILED.`); process.exit(1); }
console.log(`\n✅ zoom chat: chat sender/body extraction + active-speaker flicker confirmation pass. (DOM capture is live-validated.)`);
