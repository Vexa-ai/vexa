/**
 * The chat reader against an in-memory Meet page: history on screen when the panel opens is not emitted, nor an old
 * line that appears above it later, a new line is emitted once however often it is rendered, a run of lines takes its group's sender, the bot's own
 * lines are skipped, and a closed panel is opened.
 */
import { createGmeetChat, type GmeetChatMessage } from '../reader.js';
import { sendGmeetChatMessage } from '../send.js';
import { openGmeetChatPanel } from '../lookups.js';
import { composerArea, e, group, message, mutate, onClick, setDoc, t, tick, toolbar } from './fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean, detail?: string) => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};

// ── Reader: prime, emit-once, grouped attribution, self + just-sent skipped ──
{
  const got: GmeetChatMessage[] = [];
  const history = group('Alice', [['m1', 'from before the bot joined']]);
  const list = e('div', { jsname: 'xySENc' }, [history.el]);
  const { area } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const lines: string[] = [];
  const chat = createGmeetChat({ onMessage: (m) => got.push(m), log: (l) => lines.push(l) });
  tick();

  check('history on screen when the panel opens is primed, not emitted', got.length === 0, JSON.stringify(got));
  check('the reader reports itself primed on the matched container',
    chat.getState().primed && chat.getState().matchedContainer === '[jsname="xySENc"]', JSON.stringify(chat.getState()));

  const bob = group('Bob', [['m2', 'hello bot']]);
  list.append(bob.el);
  mutate();
  check('a new message from another participant emits once',
    got.length === 1 && got[0].sender === 'Bob' && got[0].text === 'hello bot', JSON.stringify(got));
  mutate(); tick();
  check('the log tells of the line, not who or what',
    lines.length > 0 && !lines.some((l) => l.includes('Bob') || l.includes('hello bot')), JSON.stringify(lines));
  check('a repeated mutation / poll does not re-emit it', got.length === 1, JSON.stringify(got));

  bob.list.append(message('m3', 'second line'));
  mutate();
  check('a second line under the same sender header is attributed to that sender',
    got.length === 2 && got[1].sender === 'Bob' && got[1].text === 'second line', JSON.stringify(got));

  // Meet re-renders the list (panel reopened): same ids, fresh nodes → nothing new.
  bob.el.remove();
  list.append(group('Bob', [['m2', 'hello bot'], ['m3', 'second line']]).el);
  mutate();
  check('a re-render under the same data-message-id does not re-emit', got.length === 2, JSON.stringify(got));

  // The id is the identity: the same words sent twice are two messages.
  list.append(group('Bob', [['m5', 'ok']]).el);
  mutate();
  list.append(group('Bob', [['m6', 'ok']]).el);
  mutate();
  check('the same text sent twice (distinct data-message-id) emits twice', got.length === 4, JSON.stringify(got));

  list.append(group('You', [['m4', 'my own message']]).el);
  mutate();
  check('the bot\'s own "You" message is skipped', got.length === 4, JSON.stringify(got));

  chat.destroy();
}

// ── Which lines are old: those of the first look, and any that appear above them ──
{
  const got: GmeetChatMessage[] = [], looks: number[] = [];
  const list = e('div', { jsname: 'xySENc' }, [group('Bo', [['m2', 'b']]).el, group('Bo', [['m3', 'c']]).el]);
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, composerArea().area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m), onFirstLook: (n) => looks.push(n) });
  tick();   // the lines on screen stand once the list has stood still
  check('the first look says how many lines there were, once', looks.join() === '2');
  const shown = [...list.kids];
  shown.forEach((l) => l.remove());
  list.append(group('Ada', [['m1', 'stop']]).el);
  shown.forEach((l) => list.append(l));
  mutate();
  check('a line that appears above them later is old', got.length === 0, JSON.stringify(got));
  list.append(group('Ada', [['m4', 'stop']]).el);
  mutate(); tick();
  check('the same words below them are new', got.length === 1 && got[0].text === 'stop' && looks.length === 1, JSON.stringify(got));
  chat.destroy();
}
{
  // Messages the page gives no id.
  const got: GmeetChatMessage[] = [];
  const plain = (sender: string, text: string) => {
    const g = group(sender, [['x', text]]);
    g.el.querySelector('[data-message-id]')?.removeAttribute('data-message-id');
    return g.el;
  };
  const list = e('div', { jsname: 'xySENc' }, [plain('Ada', 'stop')]);
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, composerArea().area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  tick();   // the lines on screen stand once the list has stood still
  list.append(plain('Ada', 'stop'));
  mutate(); tick();
  check('without ids: the same words by the same person again are a new line, once', got.length === 1, JSON.stringify(got));
  chat.destroy();
}

// ── The text the bot just sent is never echoed back, even under a non-"You" label ──
{
  const got: GmeetChatMessage[] = [];
  const list = e('div', { jsname: 'xySENc' }, []);
  const { area, send } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  tick();   // the lines on screen stand once the list has stood still
  // Meet renders the sent line (under a label that is not "You") when the send button is clicked.
  onClick((el) => { if (el === send) { list.append(group('Vexa Notetaker', [['s1', 'auto reply']]).el); mutate(); } });
  const ok = await sendGmeetChatMessage('auto reply');
  onClick(null);
  check('the just-sent text is skipped by the reader', ok.ok && got.length === 0, `${JSON.stringify(ok)} ${JSON.stringify(got)}`);
  list.append(group('Carol', [['c1', 'auto reply']]).el);
  mutate();
  check('the recent-sent entry is consumed — the same words from a person later still emit',
    got.length === 1 && got[0].sender === 'Carol', JSON.stringify(got));
  chat.destroy();

  const named: GmeetChatMessage[] = [];
  const list2 = e('div', { jsname: 'xySENc' }, []);
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list2, composerArea().area])]));
  const chat2 = createGmeetChat({ selfName: 'Vexa Notetaker', onMessage: (m) => named.push(m) });
  tick();   // the lines on screen stand once the list has stood still
  list2.append(group('Vexa Notetaker', [['n1', 'typed by hand into the bot']]).el);
  mutate();
  check('a message under the bot\'s own display name (selfName) is skipped', named.length === 0, JSON.stringify(named));
  chat2.destroy();
}

// ── Live Meet renders the bot's OWN line with no sender header (right-aligned, time only), and
//    may render it more than once — a pending node, then the confirmed one under a new
//    data-message-id. Every render of it is the bot's own; a person typing the same words is not. ──
{
  const got: GmeetChatMessage[] = [];
  const list = e('div', { jsname: 'xySENc' }, []);
  const { area, send, textarea } = composerArea();
  const ownLine = (id: string, text: string) => e('div', { class: 'Ss4fHf' }, [t('div', '9:47 PM', { class: 'MuzmKe' }), e('div', { class: 'beTDc' }, [message(id, text)])]);
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const chat = createGmeetChat({ selfName: 'Vexa B', onMessage: (m) => got.push(m) });
  tick();   // the lines on screen stand once the list has stood still
  onClick((el) => { if (el === send) { const pending = ownLine('tmp-1', textarea.value); list.append(pending); mutate(); pending.remove(); list.append(ownLine('srv-9', textarea.value)); mutate(); } });
  const ok = await sendGmeetChatMessage('car22d-B-plain-run1');
  onClick(null);
  tick();
  check('the bot\'s own unlabelled line, rendered twice under two ids, is never emitted', ok.ok && got.length === 0, `${JSON.stringify(ok)} ${JSON.stringify(got)}`);
  list.append(group('Carol', [['c9', 'car22d-B-plain-run1']]).el);
  mutate();
  check('a person typing the same words afterwards is still emitted', got.length === 1 && got[0].sender === 'Carol', JSON.stringify(got));
  chat.destroy();
}

// ── A closed panel is opened; an empty panel primes without swallowing the first message ──
{
  const got: GmeetChatMessage[] = [];
  const bar = toolbar(false);
  const toggle = bar.querySelector('button[aria-label*="Chat with everyone" i]')!;
  const aside = e('aside', {}, []);
  const list = e('div', { jsname: 'xySENc' }, []);
  onClick((el) => { if (el === toggle) { el.setAttribute('aria-pressed', 'true'); aside.append(list); aside.append(composerArea().area); } });
  setDoc(e('body', {}, [bar, aside]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  check('the reader clicks the "Chat with everyone" toggle when the panel is closed', toggle.clicks === 1, `clicks=${toggle.clicks}`);
  tick();
  tick();
  check('the opened (empty) panel primes once it has stood still', chat.getState().primed && chat.getState().panelOpen, JSON.stringify(chat.getState()));
  list.append(group('Dana', [['d1', 'first message after open']]).el);
  mutate();
  check('the first message into an empty, primed panel is emitted', got.length === 1 && got[0].sender === 'Dana', JSON.stringify(got));
  check('openGmeetChatPanel does not click a toggle that is already pressed', openGmeetChatPanel() && toggle.clicks === 1, `clicks=${toggle.clicks}`);
  onClick(null);
  chat.destroy();
}

// ── The toggle says "open" before the list is drawn: a line drawn then is an old one ──
{
  const got: GmeetChatMessage[] = [];
  const list = e('div', { jsname: 'xySENc' }, []);
  const { area } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  list.append(group('Alice', [['s1', 'stop']]).el);
  mutate();
  tick();
  check('a line drawn after the first look and before the list settles is not emitted', got.length === 0, JSON.stringify(got));
  tick();
  check('the reader primes once the list has looked the same for a while', chat.getState().primed, JSON.stringify(chat.getState()));
  list.append(group('Bob', [['s2', 'hello']]).el);
  mutate();
  check('a line written after that is emitted', got.length === 1 && got[0].sender === 'Bob', JSON.stringify(got));
  chat.destroy();
}

// ── A chat that keeps moving is read once the reader has waited three settles from its first look ──
{
  const got: GmeetChatMessage[] = [];
  const list = e('div', { jsname: 'xySENc' }, []);
  const { area } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  for (let i = 0; i < 4; i++) { list.append(group('Ann', [[`b${i}`, `busy ${i}`]]).el); mutate(); tick(); }
  check('a chat that changes at every look is read after the cap', chat.getState().primed, JSON.stringify(chat.getState()));
  list.append(group('Bob', [['b9', 'stop']]).el);
  mutate();
  check('and a line written then is passed on', got.some((m) => m.text === 'stop'), JSON.stringify(got));
  chat.destroy();
}

// ── Two empty looks in a row are not yet a drawn list ──
{
  const got: GmeetChatMessage[] = [];
  const list = e('div', { jsname: 'xySENc' }, []);
  const { area } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('aside', {}, [list, area])]));
  const chat = createGmeetChat({ onMessage: (m) => got.push(m) });
  tick(250);
  tick(250);
  list.append(group('Alice', [['e1', 'stop']]).el);
  mutate();
  tick(250);
  check('a line drawn after a few quick empty looks is old', got.length === 0, JSON.stringify(got));
  tick();
  list.append(group('Bob', [['e2', 'hello']]).el);
  mutate();
  check('a line written once the list has stood still is new', got.length === 1 && got[0].sender === 'Bob', JSON.stringify(got));
  chat.destroy();
}

// ── Whether a line written now would be read ──
{
  const list = e('div', { jsname: 'xySENc' }, []);
  const bar = toolbar(true), { area } = composerArea(), aside = e('aside', {}, [list, area]);
  setDoc(e('body', {}, [bar, aside]));
  const toggle = bar.querySelector('button[aria-label*="Chat with everyone" i]')!;
  const chat = createGmeetChat({ onMessage: () => { /* not looked at here */ } });
  tick();
  check('an open chat in which no line was found yet is not known to be readable', !chat.getState().reading);
  list.append(group('You', [['n1', 'the notice']]).el);
  mutate();
  check('a chat whose lines are found is read', chat.getState().reading, JSON.stringify(chat.getState()));
  toggle.setAttribute('aria-pressed', 'false'); area.remove(); list.remove();
  tick();
  check('a closed panel is not', !chat.getState().reading);
  toggle.setAttribute('aria-pressed', 'true'); aside.append(list);
  tick();
  check('nor is a chat nobody can write in', !chat.getState().reading);
  aside.append(area);
  tick();
  check('open again: read', chat.getState().reading, JSON.stringify(chat.getState()));
  const lines = [...list.kids];
  lines.forEach((l) => l.remove());
  mutate();
  check('open, with its list not filled yet: not read, though lines were seen before', !chat.getState().reading);
  lines.forEach((l) => list.append(l));
  mutate();
  check('filled again: read', chat.getState().reading);
  list.remove();
  check('a list that left the page is not read, before the next look too', !chat.getState().reading);
  aside.append(list);
  const now = Date.now;
  Date.now = () => now() + 60_000;
  check('a reader that stopped looking does not read', !chat.getState().reading);
  Date.now = now;
  chat.destroy();
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ gmeet chat reader: all checks passed');
process.exit(failed ? 1 : 0);
